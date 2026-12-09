"""Payment checkout boundary and compatibility exports."""

import logging
from django.db import transaction
from apps.audit import services as audit
from apps.makerspaces.platform import member_payment_return_url
from apps.payments import stripe_client
from apps.payments.amounts import (
    application_fee_amount as _application_fee_amount,
    normalize_currency,
    normalize_major_amount,
    validate_payment_amount,
)
from apps.payments.connect import refresh_connected_account, restrict_account_status
from apps.payments.member_scope import member_payment_queryset
from apps.payments.models import (
    MakerspacePaymentSettings,
    Payment,
    PlatformStripeConnectSettings,
)
from apps.payments.resolution import resolve_payment_source, source_for_payment
from apps.payments.services_checkout_audit import record_checkout_created
from apps.payments.services_checkout_provider import _checkout_idempotency_key, _create_checkout_via_provider
from apps.payments.subject_state import saved_pending_checkout_url, subject_closed
from apps.payments.subjects import resolve_subject_labels, subject_label
from apps.payments.services_webhooks import (
    apply_connect_webhook_event,
    apply_razorpay_webhook_event,
    apply_webhook_event,
)

logger = logging.getLogger(__name__)


class PaymentRailConflict(Exception):
    pass


@transaction.atomic
def create_payment(
    *, makerspace, subject_type, subject_id, member, amount, currency, created_by,
    via_makerspace=None, subject_label="", activation_at=None,
):
    from apps.payments.availability import new_charges_allowed_locked

    if not new_charges_allowed_locked(makerspace):
        raise stripe_client.PaymentsUnavailable("Payments are disabled for this makerspace.")
    source = resolve_payment_source(makerspace)
    if source is None:
        raise stripe_client.PaymentsUnavailable(
            "Payments are not configured for this makerspace."
        )
    provider = source.provider
    connected_account_id = source.connected_account_id
    currency = normalize_currency(currency)
    amount = normalize_major_amount(amount)
    fee_amount = _application_fee_amount(
        amount, source.application_fee_bps, currency, source.vendor
    )
    payment = Payment.objects.create(
        makerspace=makerspace,
        subject_type=subject_type,
        subject_id=subject_id,
        member=member,
        via_makerspace=via_makerspace,
        subject_label=(subject_label or "")[:255],
        amount=amount,
        currency=currency,
        created_by=created_by,
        # Stamped at creation from whatever resolved NOW, and immutable thereafter: a
        # space that switches vendor must still settle and expire the charges it raised
        # under the old one, and moving a row between vendors would point it at a
        # merchant account that never took the money.
        provider=source.vendor,
        stripe_provider=provider,
        stripe_connected_account_id=connected_account_id,
        stripe_application_fee_amount=fee_amount,
    )
    # Raising a charge is when a member incurs a debt; the log previously recorded
    # only its settlement.
    audit.record(
        created_by,
        "payment.created",
        makerspace=makerspace,
        target=payment,
        meta={
            "payment_id": payment.pk,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "amount": str(amount),
            "currency": payment.currency,
            "via_makerspace_id": via_makerspace.pk if via_makerspace else None,
            **({"activated_at": activation_at.isoformat()} if activation_at else {}),
            "before": None, "after": {"status": payment.status},
        },
    )
    return payment


def create_checkout(payment):
    """Schedule checkout creation; Stripe failure is deliberately never caller-visible."""
    transaction.on_commit(
        lambda: _create_checkout_safely(payment.pk, actor=payment.created_by)
    )


def _create_checkout_safely(payment_id, *, actor=None):
    try:
        create_checkout_url(payment_id, actor=actor)
    except Exception:
        logger.exception("payment_checkout_creation_failed", extra={"payment_id": payment_id})


def create_checkout_url(payment_id, *, actor=None, member_makerspace_id=None):
    """Create and persist a pending payment's Checkout URL exactly once."""
    checkout_url = _create_checkout_url_atomic(
        payment_id, actor=actor, member_makerspace_id=member_makerspace_id,
    )
    if checkout_url is None:
        raise stripe_client.PaymentsUnavailable("Stripe Connect account cannot accept charges.")
    return checkout_url


def _create_checkout_url_atomic(payment_id, *, actor=None, member_makerspace_id=None):
    rows = Payment.objects.filter(pk=payment_id)
    if member_makerspace_id is not None:
        # An existing debt is payable by its owner after membership ends. Apply
        # owner and routing scope again when acquiring the payment lock below.
        if not getattr(actor, "is_authenticated", False):
            return ""
        rows = member_payment_queryset(actor, member_makerspace_id).filter(pk=payment_id)
    payment_snapshot = rows.filter(status=Payment.Status.PENDING).only(
        "makerspace_id", "stripe_provider",
    ).first()
    if payment_snapshot is None:
        return ""
    is_connect = payment_snapshot.stripe_provider == Payment.StripeProvider.CONNECT
    with transaction.atomic():
        # Lock platform settings (Connect only) then makerspace
        # settings -> Payment. Credential updates take their corresponding
        # settings lock before checking Payment rows. Payment-only reconciliation
        # must never acquire either settings lock, keeping the order acyclic.
        platform = None
        if is_connect:
            platform = (
                PlatformStripeConnectSettings.objects.select_for_update()
                .filter(pk=1)
                .first()
            )
        merchant = (
            MakerspacePaymentSettings.objects.select_for_update()
            .filter(makerspace_id=payment_snapshot.makerspace_id)
            .first()
        )
        payment = rows.select_for_update(of=("self",)).select_related("makerspace").filter(
            makerspace_id=payment_snapshot.makerspace_id,
            stripe_provider=payment_snapshot.stripe_provider,
        ).first()
        if payment is None or payment.status != Payment.Status.PENDING:
            return ""
        if subject_closed(payment):
            return ""
        # Reuse an existing link even on a legacy row that also records a native
        # rail. The rail restriction blocks new sessions.
        if saved_url := saved_pending_checkout_url(payment):
            return saved_url
        if payment.online_rail == Payment.OnlineRail.NATIVE_PAYMENT_INTENT:
            raise PaymentRailConflict('The payment already uses the native payment rail.')
        if is_connect and platform is None:
            raise stripe_client.PaymentsUnavailable("Stripe Connect is not configured.")
        amount_minor = validate_payment_amount(payment)
        prior_rail = payment.online_rail
        if payment.online_rail is None:
            payment.online_rail = Payment.OnlineRail.CHECKOUT
        source = source_for_payment(payment)
        if source is None:
            raise stripe_client.PaymentsUnavailable("Payments are not configured.")
        if is_connect:
            if (
                merchant is None
                or merchant.connect_account_id
                != payment.stripe_connected_account_id
            ):
                raise stripe_client.PaymentsUnavailable(
                    "Stripe Connect account is unavailable."
                )
            try:
                refreshed = refresh_connected_account(merchant, actor=actor)
            except stripe_client.PaymentsUnavailable:
                restrict_account_status(merchant, actor=actor)
                return None
            if not (
                refreshed.connect_status == MakerspacePaymentSettings.ConnectStatus.ACTIVE
                and refreshed.connect_charges_enabled
            ):
                restrict_account_status(merchant, actor=actor)
                return None
        # Return the payer to the space they reached the charge THROUGH, not the one that
        # owns it. For a collaborative-event charge those differ: host A owns the payment,
        # member space B routed it, and B is the only member area the visitor can actually
        # sign into -- `via_makerspace` is exactly that routing record. Sending them to A
        # lands them in a space where they hold no membership. Archived spaces then resolve
        # to the central recovery route instead of a dead tenant domain. Both the Stripe
        # branch below and the provider seam read this one value.
        member_url = member_payment_return_url(
            payment.via_makerspace or payment.makerspace
        )
        if not member_url:
            logger.warning("payment_checkout_return_url_unavailable", extra={"payment_id": payment_id})
            raise stripe_client.PaymentsUnavailable("A payment return URL is not configured.")
        label = subject_label(payment, resolve_subject_labels([payment]))
        if payment.provider != Payment.Provider.STRIPE:
            # Non-Stripe rows use the same validated amounts through the provider seam.
            checkout_url = _create_checkout_via_provider(
                payment, source, label, member_url
            )
            record_checkout_created(payment, actor=actor, prior_rail=prior_rail)
            return checkout_url
        checkout_params = {
            "mode": "payment",
            "client_reference_id": str(payment.pk),
            "success_url": f"{member_url}?checkout=success",
            "cancel_url": f"{member_url}?checkout=cancelled",
            "metadata": {"payment_id": str(payment.pk), "makerspace_id": str(payment.makerspace_id)},
            "line_items": [{"price_data": {"currency": payment.currency.lower(), "unit_amount": amount_minor, "product_data": {"name": label}}, "quantity": 1}],
        }
        if payment.stripe_application_fee_amount:
            checkout_params["payment_intent_data"] = {
                "application_fee_amount": payment.stripe_application_fee_amount
            }
        session = stripe_client.create_checkout_session(
            source,
            idempotency_key=_checkout_idempotency_key(payment),
            **checkout_params,
        )
        session_id, checkout_url = _value(session, "id"), _value(session, "url")
        if not session_id or not checkout_url:
            raise stripe_client.PaymentsUnavailable("Stripe did not return a Checkout URL.")
        payment.stripe_checkout_session_id = session_id
        payment.stripe_checkout_url = checkout_url
        payment.stripe_checkout_session_expired_at = None
        # Written in step with the historic columns. Migration 0010 backfilled existing
        # rows for the same reason: a checkout only the Stripe-shaped columns know about
        # is invisible to every provider-agnostic path added from here on.
        payment.external_order_id = session_id
        payment.checkout_url = checkout_url
        payment.save(
            update_fields=[
                "stripe_checkout_session_id",
                "stripe_checkout_url",
                "stripe_checkout_session_expired_at",
                "external_order_id",
                "checkout_url",
                "online_rail",
                "updated_at",
            ]
        )
        record_checkout_created(payment, actor=actor, prior_rail=prior_rail)
        return checkout_url


def _value(value, key):
    return value.get(key) if isinstance(value, dict) else getattr(value, key, None)


# Compatibility imports for established machine-service callers.
from apps.payments.reconciliation import mark_offline, waive  # noqa: E402

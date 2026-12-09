import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit import services as audit
from apps.payments.models import Payment, ProcessedStripeEvent
from apps.payments.amounts import validate_payment_amount
from apps.payments.terminal_settlement import settle_capture
from apps.makerspaces.models import Makerspace
from apps.makerspaces.servability import is_servable


logger = logging.getLogger(__name__)


def apply_webhook_event(
    makerspace,
    event,
    *,
    provider=Payment.StripeProvider.RAW,
    connected_account_id=None,
):
    event_id = _value(event, "id")
    if not event_id or not is_servable(makerspace, allow_archived=True):
        return None
    event_type, data = _value(event, "type"), _value(event, "data") or {}
    obj = _value(data, "object") or {}
    if event_type not in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.expired",
        "payment_intent.succeeded",
    }:
        return None
    if event_type == "checkout.session.completed" and _value(
        obj, "payment_status"
    ) != "paid":
        return None
    session_id = (
        _value(obj, "id")
        if event_type in {
            "checkout.session.completed",
            "checkout.session.async_payment_succeeded",
            "checkout.session.expired",
        }
        else None
    )
    intent_id = _value(obj, "payment_intent") or (
        _value(obj, "id") if event_type == "payment_intent.succeeded" else None
    )
    if not session_id and not intent_id:
        return None
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update(no_key=True).filter(pk=makerspace.pk).first()
        if makerspace is None or not is_servable(makerspace, allow_archived=True):
            return None
        identifiers = Q()
        if session_id:
            identifiers |= Q(stripe_checkout_session_id=session_id)
        if intent_id:
            identifiers |= Q(stripe_payment_intent_id=intent_id)
        payments = Payment.objects.select_for_update().filter(
            makerspace=makerspace, provider=Payment.Provider.STRIPE, stripe_provider=provider
        )
        if connected_account_id is not None:
            payments = payments.filter(
                stripe_connected_account_id=connected_account_id
            )
        matches = list(payments.filter(identifiers).order_by("pk")[:2])
        if len(matches) > 1:
            logger.warning("stripe_capture_ambiguous", extra={"makerspace_id": makerspace.pk, "event_id": event_id})
            return None
        payment = matches[0] if matches else None
        if payment is None:
            if event_type != "checkout.session.expired":
                logger.warning("stripe_capture_unmatched", extra={
                    "makerspace_id": makerspace.pk, "event_id": event_id,
                })
            return None
        if not _record_once(makerspace, event_id):
            return None
        if event_type == "checkout.session.expired":
            if payment.status != Payment.Status.PENDING:
                return None
            old_session_id = payment.stripe_checkout_session_id
            payment.stripe_checkout_session_expired_at = timezone.now()
            payment.stripe_checkout_session_id = None
            payment.stripe_checkout_url = ""
            # The generic columns mirror the Stripe ones (see services.py); left set,
            # create_checkout_url would keep handing out this dead link forever.
            payment.external_order_id = None
            payment.checkout_url = ""
            payment.save(update_fields=[
                "stripe_checkout_session_expired_at", "stripe_checkout_session_id",
                "stripe_checkout_url", "external_order_id", "checkout_url", "updated_at",
            ])
            audit.record(
                None,
                "payment.checkout_expired",
                makerspace=makerspace,
                target=payment,
                meta={
                    "stripe_event_id": event_id,
                    "before": {"session_id": old_session_id},
                    "after": {"session_id": None, "closed_at": payment.stripe_checkout_session_expired_at.isoformat()},
                },
            )
            return payment
        if not isinstance(intent_id, str) or not intent_id or (
            payment.stripe_payment_intent_id and intent_id != payment.stripe_payment_intent_id
        ):
            audit.record(
                None, "payment.capture_identity_mismatch", makerspace=makerspace, target=payment,
                meta={"stripe_event_id": event_id},
            )
            return None
        amount_key = "amount_received" if event_type == "payment_intent.succeeded" else "amount_total"
        amount, currency = _value(obj, amount_key), _value(obj, "currency")
        if not _matches_snapshot(payment, amount, currency):
            _audit_mismatch(payment, event_id, amount, currency)
            return None
        return settle_capture(payment, event_id=event_id, capture_id=intent_id)


def apply_connect_webhook_event(event):
    event_id = _value(event, "id")
    event_type = _value(event, "type")
    data = _value(event, "data") or {}
    obj = _value(data, "object") or {}
    account_id = _value(event, "account") or _value(obj, "id")
    event_created = _value(event, "created")
    if not event_id or not account_id:
        return None
    if event_type in {"account.updated", "account.application.deauthorized"}:
        from apps.payments.services_connect_events import apply_account_event

        return apply_account_event(event_id, event_type, account_id, event_created=event_created)

    session_id = (
        _value(obj, "id") if str(event_type).startswith("checkout.session.") else None
    )
    intent_id = _value(obj, "payment_intent") or (
        _value(obj, "id") if event_type == "payment_intent.succeeded" else None
    )
    identifiers = Q()
    if session_id:
        identifiers |= Q(stripe_checkout_session_id=session_id)
    if intent_id:
        identifiers |= Q(stripe_payment_intent_id=intent_id)
    if not identifiers:
        return None
    payment = (
        Payment.objects.filter(
            provider=Payment.Provider.STRIPE, stripe_provider=Payment.StripeProvider.CONNECT,
            stripe_connected_account_id=account_id,
        )
        .filter(identifiers)
        .select_related("makerspace")
        .first()
    )
    if payment is None:
        if event_type in {"checkout.session.completed", "checkout.session.async_payment_succeeded", "payment_intent.succeeded"}:
            logger.warning("stripe_connect_capture_unmatched", extra={"event_id": event_id, "account_id": account_id})
        return None
    return apply_webhook_event(
        payment.makerspace,
        event,
        provider=Payment.StripeProvider.CONNECT,
        connected_account_id=account_id,
    )


def _record_once(makerspace, event_id, provider=Payment.Provider.STRIPE):
    """Claim an event id, scoped by provider.

    Two vendors can mint the same event id; without the provider in the key the second
    one would be swallowed as a duplicate and a real charge would never settle.
    """
    _, created = ProcessedStripeEvent.objects.get_or_create(
        makerspace=makerspace, provider=provider, stripe_event_id=event_id
    )
    return created


def apply_razorpay_webhook_event(makerspace, event):
    """Settle a VERIFIED Razorpay event. `event` is a providers.base.WebhookEvent.

    Same discipline as the Stripe path, and for the same reasons:

    * The row is found by the ids the provider echoed back, never by anything the payer
      supplied, and is locked before it is read.
    * Settlement happens **regardless of the live capability toggle**. A real charge must
      never be stranded because someone unticked a feature between checkout and callback.
    * A paid event after waiver corrects the ledger; one after offline settlement raises
      an explicit refund-required audit condition instead of silently double-settling.
    """
    if not is_servable(makerspace, allow_archived=True) or not event.event_id or not event.is_paid:
        # Non-payment events are not recorded: claiming their id would make a later
        # genuine settlement carrying the same delivery id read as a duplicate.
        return None
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update(no_key=True).filter(pk=makerspace.pk).first()
        if makerspace is None or not is_servable(makerspace, allow_archived=True):
            return None
        identifiers = Q()
        if event.order_id:
            identifiers |= Q(external_order_id=event.order_id)
        if event.payment_id:
            identifiers |= Q(external_payment_id=event.payment_id)
        if not identifiers:
            return None
        payment = (
            Payment.objects.select_for_update()
            .filter(makerspace=makerspace, provider=Payment.Provider.RAZORPAY)
            .filter(identifiers)
            .first()
        )
        if payment is None:
            return None
        if not _record_once(makerspace, event.event_id, Payment.Provider.RAZORPAY):
            return None
        if not _matches_snapshot(payment, event.amount_minor, event.currency):
            _audit_mismatch(payment, event.event_id, event.amount_minor, event.currency)
            return None
        if not event.payment_id:
            logger.warning("razorpay_capture_missing_id", extra={"event_id": event.event_id, "payment_id": payment.pk})
            return None
        return settle_capture(payment, event_id=event.event_id, capture_id=event.payment_id)


def _matches_snapshot(payment, amount, currency):
    return (
        type(amount) is int
        and amount == validate_payment_amount(payment)
        and isinstance(currency, str)
        and currency.lower() == payment.currency.lower()
    )


def _audit_mismatch(payment, event_id, amount, currency):
    audit.record(
        None, "payment.capture_mismatch", makerspace=payment.makerspace, target=payment,
        meta={
            "event_id": event_id, "provider": payment.provider,
            "expected_amount_minor": validate_payment_amount(payment), "expected_currency": payment.currency,
            "received_amount_minor": amount if type(amount) is int else None,
            "received_currency": currency if isinstance(currency, str) and len(currency) == 3 else None,
        },
    )


def _value(value, key):
    return value.get(key) if isinstance(value, dict) else getattr(value, key, None)

from cryptography.fernet import InvalidToken
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit import services as audit
from apps.payments import stripe_client


RAW_CREDENTIAL_FIELDS = ("stripe_secret_key", "stripe_webhook_secret")
PENDING_RAW_CREDENTIAL_ERROR = (
    "Cannot change raw Stripe credentials while raw Stripe payments are pending or may still settle."
)
PENDING_CONNECT_CREDENTIAL_ERROR = (
    "Cannot change platform Stripe credentials while Connect payments are pending or may still settle."
)


def validate_raw_credential_changes(
    payment_settings, changes, *, persist_closed=False, actor=None
):
    """Reject supplied raw credential mutations that would strand pending sessions."""
    if payment_settings is None or not payment_settings.pk:
        return

    changed_fields = []
    for field in RAW_CREDENTIAL_FIELDS:
        if field not in changes:
            continue
        try:
            current_value = getattr(payment_settings, f"get_{field}")()
        except (ImproperlyConfigured, InvalidToken):
            current_value = None
        if changes[field] != current_value:
            changed_fields.append(field)
    if not changed_fields:
        return

    from apps.payments.models import Payment

    if persist_closed:
        possibly_live_sessions_exist = _potentially_live_sessions_exist(
            provider=Payment.StripeProvider.RAW,
            makerspace=payment_settings.makerspace,
            persist_closed=True, actor=actor,
        )
    else:
        # Boundary validation must stay local and fast. The locked update path
        # performs the authoritative Stripe check for terminal sessions.
        possibly_live_sessions_exist = Payment.objects.filter(
            makerspace=payment_settings.makerspace,
            stripe_provider=Payment.StripeProvider.RAW,
            status=Payment.Status.PENDING,
        ).filter(_open_stripe_rail()).exists()
    if possibly_live_sessions_exist:
        raise ValidationError(
            {field: PENDING_RAW_CREDENTIAL_ERROR for field in changed_fields}
        )


def raw_credential_is_unreadable(payment_settings, field):
    if payment_settings is None or not payment_settings.pk:
        return False
    try:
        getattr(payment_settings, f"get_{field}")()
    except (ImproperlyConfigured, InvalidToken):
        return True
    return False


def update_payment_settings(payment_settings, changes, *, actor=None, audit_settings=True):
    """Validate and persist settings while holding the checkout coordination lock."""
    from apps.payments.models import MakerspacePaymentSettings

    with transaction.atomic():
        if not payment_settings.pk:
            payment_settings, _ = MakerspacePaymentSettings.objects.get_or_create(
                makerspace=payment_settings.makerspace,
            )
        # Lock order matches checkout: settings first, then any Payment query.
        # Holding this row through validation and save closes the gap where a
        # checkout session could otherwise appear before credential commit.
        locked = MakerspacePaymentSettings.objects.select_for_update().get(pk=payment_settings.pk)
        before = _safe_settings(locked)
        credential_changes = {
            field: changes[field] for field in RAW_CREDENTIAL_FIELDS if field in changes
        }
        validate_raw_credential_changes(
            locked, credential_changes, persist_closed=True, **({"actor": actor} if actor else {})
        )
        for field, value in changes.items():
            setter = getattr(locked, f"set_{field}", None)
            if field in RAW_CREDENTIAL_FIELDS and setter is not None:
                setter(value)
            else:
                setattr(locked, field, value)
        locked.save()
        if actor is not None and audit_settings:
            _audit_settings(actor, locked, before, changes)
        return locked


def _open_stripe_rail():
    return Q(
        stripe_checkout_session_id__isnull=False,
        stripe_checkout_session_expired_at__isnull=True,
    ) | Q(
        online_rail="native_payment_intent", stripe_payment_intent_id__isnull=False,
    )


def _potentially_live_sessions_exist(
    *, provider, makerspace=None, account_id=None, persist_closed=False, actor=None
):
    from apps.payments.models import Payment
    from apps.payments.resolution import source_for_payment

    sessions = Payment.objects.filter(
        stripe_provider=provider,
    ).filter(_open_stripe_rail()).exclude(status=Payment.Status.PAID_ONLINE).filter(
        late_refunded_at__isnull=True,
    ).order_by("pk")
    if makerspace is not None:
        sessions = sessions.filter(makerspace=makerspace)
    if account_id is not None:
        sessions = sessions.filter(stripe_connected_account_id=account_id)
    if persist_closed:
        sessions = sessions.select_for_update()

    confirmed_closed = []
    for payment in sessions:
        source = source_for_payment(payment)
        if source is None:
            return True
        if payment.online_rail == Payment.OnlineRail.NATIVE_PAYMENT_INTENT:
            try:
                intent = stripe_client.retrieve_payment_intent(source, payment.stripe_payment_intent_id)
                status = intent.get("status") if isinstance(intent, dict) else intent.status
            except Exception:
                return True
            # A succeeded intent may still be awaiting its signed settlement callback.
            if payment.status == Payment.Status.PENDING or status != "canceled":
                return True
            continue
        try:
            is_closed = stripe_client.checkout_session_is_closed(
                source, payment.stripe_checkout_session_id
            )
        except Exception:
            is_closed = False
        if not is_closed:
            return True
        confirmed_closed.append(payment)

    if persist_closed:
        for payment in confirmed_closed:
            session_id = payment.stripe_checkout_session_id
            payment.stripe_checkout_session_expired_at = timezone.now()
            payment.stripe_checkout_session_id = None
            payment.stripe_checkout_url = ""
            # The generic columns mirror the Stripe ones (see services.py); left set,
            # create_checkout_url would keep handing out this dead link forever.
            payment.external_order_id = None
            payment.checkout_url = ""
            payment.save(
                update_fields=[
                    "stripe_checkout_session_expired_at",
                    "stripe_checkout_session_id",
                    "stripe_checkout_url",
                    "external_order_id",
                    "checkout_url",
                    "updated_at",
                ]
            )
            audit.record(
                actor, "payment.checkout_expired", makerspace=payment.makerspace, target=payment,
                meta={
                    "reason": "credential_rotation",
                    "before": {"session_id": session_id, "closed_at": None},
                    "after": {"session_id": None, "closed_at": payment.stripe_checkout_session_expired_at.isoformat()},
                },
            )
    return False

def validate_platform_credential_changes(
    platform_settings, changes, *, persist_closed=False, actor=None
):
    """Reject platform credential mutations that would strand Connect sessions."""
    changed_fields = []
    for field in RAW_CREDENTIAL_FIELDS:
        if field not in changes:
            continue
        try:
            current_value = getattr(platform_settings, f"get_{field}")()
        except Exception:
            current_value = None
        if changes[field] != current_value:
            changed_fields.append(field)
    if not changed_fields:
        return

    from apps.payments.models import Payment

    if persist_closed:
        possibly_live_sessions_exist = _potentially_live_sessions_exist(
            provider=Payment.StripeProvider.CONNECT,
            persist_closed=True, actor=actor,
        )
    else:
        possibly_live_sessions_exist = Payment.objects.filter(
            stripe_provider=Payment.StripeProvider.CONNECT,
            status=Payment.Status.PENDING,
        ).filter(_open_stripe_rail()).exists()
    if possibly_live_sessions_exist:
        raise ValidationError(
            {field: PENDING_CONNECT_CREDENTIAL_ERROR for field in changed_fields}
        )


def update_platform_payment_settings(platform_settings, changes, *, actor=None, audit_settings=True):
    """Lock, validate, encrypt, and persist the singleton platform settings row."""
    from apps.payments.models import PlatformStripeConnectSettings

    with transaction.atomic():
        PlatformStripeConnectSettings.objects.get_or_create(pk=1)
        locked = PlatformStripeConnectSettings.objects.select_for_update().get(pk=1)
        before = _safe_settings(locked)
        credential_changes = {
            field: changes[field] for field in RAW_CREDENTIAL_FIELDS if field in changes
        }
        validate_platform_credential_changes(
            locked, credential_changes, persist_closed=True, **({"actor": actor} if actor else {})
        )
        for field, value in changes.items():
            setter = getattr(locked, f"set_{field}", None)
            if field in RAW_CREDENTIAL_FIELDS and setter is not None:
                setter(value)
            else:
                setattr(locked, field, value)
        locked.save()
        if actor is not None and audit_settings:
            _audit_settings(actor, locked, before, changes)
        return locked


def _safe_settings(row):
    fields = (
        "provider", "default_currency", "application_fee_bps", "connect_status",
        "stripe_connect_client_id",
    )
    values = {field: getattr(row, field) for field in fields if hasattr(row, field)}
    credential_fields = (*RAW_CREDENTIAL_FIELDS, "stripe_publishable_key", "razorpay_key_id",
                         "razorpay_key_secret", "razorpay_webhook_secret")
    values.update({f"{field}_set": bool(getattr(row, field)) for field in credential_fields if hasattr(row, field)})
    return values


def _audit_settings(actor, row, before, changes):
    makerspace = getattr(row, "makerspace", None)
    action = "payments.settings_updated" if makerspace else "platform.stripe_connect_settings_updated"
    audit.record(
        actor, action, makerspace=makerspace, target=row,
        meta={
            "changed_fields": sorted(changes), "before": before, "after": _safe_settings(row),
        },
    )

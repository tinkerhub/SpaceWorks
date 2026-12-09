"""Settle provider receipts and record refund liabilities for terminal charges."""

from django.db import connection
from django.utils import timezone

from apps.audit import services as audit
from apps.payments.models import Payment
from apps.payments.refunds import mark_late_refund_due, mark_refund_due, refund_metadata
from apps.payments.subject_state import subject_closed


def settle_capture(payment, *, event_id, capture_id):
    """Apply a verified capture while holding the payment lock."""
    prior_status = payment.status
    stripe = payment.provider == Payment.Provider.STRIPE
    field = "stripe_payment_intent_id" if stripe else "external_payment_id"
    metadata = {
        **refund_metadata(payment),
        "provider": payment.provider,
        "event_id": event_id,
        "capture_id": capture_id,
        "prior_status": prior_status,
    }
    if stripe:
        metadata["stripe_event_id"] = event_id
    if prior_status == Payment.Status.PAID_ONLINE:
        return payment
    if prior_status == Payment.Status.PENDING:
        payment.status = Payment.Status.PAID_ONLINE
        setattr(payment, field, capture_id)
        payment.save(update_fields=["status", field, "updated_at"])
        action = "payment.paid_online"
    else:
        if prior_status == Payment.Status.WAIVED:
            promote_waived_to_paid_online(payment, **{field: capture_id})
        elif not mark_late_refund_due(payment, capture_id=capture_id, event_id=event_id):
            return payment
        action = "payment.paid_after_terminal"
    metadata.update({
        "resolved_status": payment.status,
        "before": {"status": prior_status}, "after": {"status": payment.status},
    })
    audit.record(None, action, makerspace=payment.makerspace, target=payment, meta=metadata)
    if prior_status == Payment.Status.PAID_OFFLINE:
        audit.record(
            None, "payment.double_paid_refund_required",
            makerspace=payment.makerspace, target=payment, meta=metadata,
        )
    if payment.status == Payment.Status.PAID_ONLINE and subject_closed(payment):
        return mark_refund_due(payment, actor=None, reason="closed_subject_capture")
    return payment


def promote_waived_to_paid_online(payment, **provider_fields):
    """Correct a locked waived row after the provider confirms real payment.

    The database GUC is transaction-scoped, and the trigger accepts only the exact
    ``waived`` to ``paid_online`` transition with an unchanged amount. Callers must hold
    the payment row lock inside an atomic block.
    """
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL app.allow_waived_online_settlement = 'on'")

    updates = {
        "status": Payment.Status.PAID_ONLINE,
        "updated_at": timezone.now(),
    }
    updates.update(provider_fields)
    changed = Payment.objects.filter(
        pk=payment.pk, status=Payment.Status.WAIVED
    ).update(**updates)
    if changed != 1:
        raise RuntimeError("The waived payment could not be settled.")
    payment.status = Payment.Status.PAID_ONLINE
    payment.updated_at = updates["updated_at"]
    for field, value in provider_fields.items():
        setattr(payment, field, value)
    return payment

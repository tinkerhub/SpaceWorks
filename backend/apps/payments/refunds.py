"""Refund-owed bookkeeping for settled charges whose subject was cancelled.

There is deliberately no gateway refund here. Cancelling a booking or an event
registration whose charge was already PAID leaves the money with the space; before this
module nothing recorded that it was owed back, so the charge simply read "paid" forever.
`refund_due_at` is that record and `refunded_at` closes it once staff have returned the
money by whatever means they took it. The charge's status is NOT changed -- a paid charge
stays paid (the terminal-immutability trigger forbids anything else) and the two markers
sit beside it, each write-once.
"""

from hashlib import sha256

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound

from apps.audit import services as audit
from apps.makerspaces.guards import require_module_locked
from apps.payments.models import Payment
from apps.payments.reconciliation import _require_subject_authority, cancel_pending

PAID_STATUSES = (Payment.Status.PAID_ONLINE, Payment.Status.PAID_OFFLINE)


class RefundNotDue(APIException):
    status_code = 409
    default_code = "refund_not_due"

    def __init__(self):
        self.detail = {
            "detail": "This payment has no refund owed.",
            "code": "refund_not_due",
        }


@transaction.atomic
def release_for_cancelled_subject(*, makerspace, subject_type, subject_id, actor, reason):
    """The one money step for a cancelled booking/registration.

    A pending charge is cancelled (so it can never be paid); a settled one is marked
    refund-owed. Waived and already-cancelled charges need nothing. Idempotent: a repeat
    returns the row unchanged and writes no second audit entry.
    """
    payment = cancel_pending(
        makerspace=makerspace, subject_type=subject_type,
        subject_id=subject_id, actor=actor,
    )
    if payment is None or payment.status not in PAID_STATUSES:
        return payment
    return mark_refund_due(payment, actor=actor, reason=reason)


@transaction.atomic
def mark_refund_due(payment, *, actor, reason):
    locked = Payment.objects.select_for_update(of=("self",)).select_related("makerspace").get(pk=payment.pk)
    if locked.status not in PAID_STATUSES or locked.refund_due_at is not None:
        return locked
    locked.refund_due_at = timezone.now()
    locked.save(update_fields=["refund_due_at", "updated_at"])
    audit.record(
        actor, "payment.refund_due", makerspace=locked.makerspace, target=locked,
        meta={
            **refund_metadata(locked), "reason": reason,
            "before": {"status": locked.status, "refund_due_at": None},
            "after": {"status": locked.status, "refund_due_at": locked.refund_due_at.isoformat()},
        },
    )
    return locked


def refund_metadata(payment):
    return {
        "subject_type": payment.subject_type, "subject_id": payment.subject_id,
        "amount": str(payment.amount), "currency": payment.currency,
    }


def mark_late_refund_due(payment, *, capture_id, event_id):
    """Record a verified capture beside the immutable terminal charge."""
    fingerprint = sha256(capture_id.encode()).hexdigest()
    if payment.late_capture_fingerprint == fingerprint:
        return False
    if payment.late_capture_fingerprint is not None:
        audit.record(
            None, "payment.unexpected_additional_capture", makerspace=payment.makerspace, target=payment,
            meta={**refund_metadata(payment), "capture_id": capture_id, "event_id": event_id},
        )
        return False
    payment.late_capture_fingerprint = fingerprint
    payment.late_refund_due_at = timezone.now()
    payment.save(update_fields=["late_capture_fingerprint", "late_refund_due_at", "updated_at"])
    audit.record(
        None, "payment.late_refund_due", makerspace=payment.makerspace, target=payment,
        meta={
            **refund_metadata(payment), "capture_id": capture_id, "event_id": event_id,
            "before": {"status": payment.status, "late_refund_due_at": None},
            "after": {"status": payment.status, "late_refund_due_at": payment.late_refund_due_at.isoformat()},
        },
    )
    return True


def mark_refunded(*, actor, makerspace_id, payment_id, channel=None, reference=None):
    return _close_refund(
        actor=actor, makerspace_id=makerspace_id, payment_id=payment_id,
        late=False, channel=channel, reference=reference,
    )


def mark_late_refunded(*, actor, makerspace_id, payment_id, channel=None, reference=None):
    return _close_refund(
        actor=actor, makerspace_id=makerspace_id, payment_id=payment_id,
        late=True, channel=channel, reference=reference,
    )


@transaction.atomic
def _close_refund(*, actor, makerspace_id, payment_id, late, channel, reference):
    """Close the receipt fixed by the action, even if a different receipt is now owed."""
    require_module_locked(makerspace_id, "payments", no_key=True)
    locked = (
        Payment.objects.select_for_update(of=("self",)).select_related("makerspace")
        .filter(makerspace_id=makerspace_id, pk=payment_id).first()
    )
    if locked is None:
        raise NotFound("Payment not found.")
    _require_subject_authority(actor, [locked])
    due_field, closed_field = (
        ("late_refund_due_at", "late_refunded_at") if late else ("refund_due_at", "refunded_at")
    )
    if getattr(locked, closed_field) is not None:
        # A double-submitted "Mark refunded" must not fail or audit twice.
        return locked
    due_at = getattr(locked, due_field)
    if due_at is None:
        raise RefundNotDue()
    refunded_at = timezone.now()
    setattr(locked, closed_field, refunded_at)
    locked.save(update_fields=[closed_field, "updated_at"])
    audit.record(
        actor, "payment.refunded", makerspace=locked.makerspace, target=locked,
        meta={
            **refund_metadata(locked), "capture_fingerprint": locked.late_capture_fingerprint if late else None,
            "due_at": due_at.isoformat(), "channel": channel, "reference": reference,
            "before": {"status": locked.status, closed_field: None},
            "after": {"status": locked.status, closed_field: refunded_at.isoformat()},
        },
    )
    return locked

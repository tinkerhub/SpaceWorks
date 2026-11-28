"""Refund-owed bookkeeping for settled charges whose subject was cancelled.

There is deliberately no gateway refund here. Cancelling a booking or an event
registration whose charge was already PAID leaves the money with the space; before this
module nothing recorded that it was owed back, so the charge simply read "paid" forever.
`refund_due_at` is that record and `refunded_at` closes it once staff have returned the
money by whatever means they took it. The charge's status is NOT changed -- a paid charge
stays paid (the terminal-immutability trigger forbids anything else) and the two markers
sit beside it, each write-once.
"""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound

from apps.audit import services as audit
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
    locked = Payment.objects.select_for_update().select_related("makerspace").get(pk=payment.pk)
    if locked.status not in PAID_STATUSES or locked.refund_due_at is not None:
        return locked
    locked.refund_due_at = timezone.now()
    locked.save(update_fields=["refund_due_at", "updated_at"])
    audit.record(
        actor, "payment.refund_due", makerspace=locked.makerspace, target=locked,
        meta={"reason": reason, "subject_type": locked.subject_type},
    )
    return locked


@transaction.atomic
def mark_refunded(*, actor, makerspace_id, payment_id):
    """Staff record that an owed refund was paid back. Same authority as mark-offline."""
    locked = (
        Payment.objects.select_for_update().select_related("makerspace")
        .filter(makerspace_id=makerspace_id, pk=payment_id).first()
    )
    if locked is None:
        raise NotFound("Payment not found.")
    _require_subject_authority(actor, [locked])
    if locked.refunded_at is not None:
        # A double-submitted "Mark refunded" must not fail or audit twice.
        return locked
    if locked.refund_due_at is None:
        raise RefundNotDue()
    locked.refunded_at = timezone.now()
    locked.save(update_fields=["refunded_at", "updated_at"])
    audit.record(
        actor, "payment.refunded", makerspace=locked.makerspace, target=locked,
        meta={"subject_type": locked.subject_type},
    )
    return locked

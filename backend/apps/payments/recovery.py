"""Record failed payment follow-up in the same transaction as the domain decision."""

import logging

from django.db import transaction
from django.db.models import Q

from apps.audit import services as audit
from apps.payments.models import Payment
from apps.payments.reconciliation import cancel_pending
from apps.payments.refunds import release_for_cancelled_subject


logger = logging.getLogger(__name__)
RELEASE_FAILED = "payment.release_failed"
CHARGE_FAILED = "payment.charge_failed"


def release_with_recovery(*, makerspace, subject, subject_type, actor, reason):
    """Preserve the non-blocking cancellation contract and make repair durable."""
    try:
        with transaction.atomic():
            return release_payment(
                makerspace=makerspace, subject_type=subject_type, subject_id=subject.pk,
                actor=actor, reason=reason,
            )
    except Exception:
        logger.exception("payment_release_failed", extra={
            "makerspace_id": makerspace.pk, "subject_type": subject_type, "subject_id": subject.pk,
        })
        activated_at = (
            subject.activated_at if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP else None
        )
        charge = charge_for_subject(makerspace, subject_type, subject.pk, activated_at=activated_at)
        audit.record(
            actor, RELEASE_FAILED, makerspace=makerspace, target=subject,
            meta={
                "subject_type": subject_type, "subject_id": subject.pk, "reason": reason,
                "activated_at": activated_at.isoformat() if activated_at else None,
                "payment_id": charge.pk if charge else None,
                "amount": str(charge.amount) if charge else None,
                "currency": charge.currency if charge else None,
                "before": {"status": charge.status} if charge else None,
                "after": {"status": charge.status if charge else None, "outcome": "release_failed"},
            },
        )
        return None



def release_payment(*, makerspace, subject_type, subject_id, actor, reason):
    kwargs = dict(makerspace=makerspace, subject_type=subject_type, subject_id=subject_id, actor=actor)
    if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP:
        return cancel_pending(**kwargs)
    return release_for_cancelled_subject(**kwargs, reason=reason)


def record_charge_failure(*, makerspace, subject, subject_type, actor, amount, currency, activated_at=None):
    logger.exception("payment_charge_failed", extra={
        "makerspace_id": makerspace.pk, "subject_type": subject_type, "subject_id": subject.pk,
    })
    audit.record(
        actor, CHARGE_FAILED, makerspace=makerspace, target=subject,
        meta={
            "subject_type": subject_type, "subject_id": subject.pk,
            "amount": str(amount), "currency": currency,
            "activated_at": activated_at.isoformat() if activated_at else None,
            "before": None, "after": {"outcome": "creation_failed"},
        },
    )


def charge_for_subject(makerspace, subject_type, subject_id, *, activated_at=None):
    rows = Payment.objects.filter(
        makerspace=makerspace, subject_type=subject_type, subject_id=subject_id,
    )
    if activated_at is not None:
        rows = rows.filter(Q(created_at__gte=activated_at) | Q(status=Payment.Status.PENDING))
    rows = rows.order_by("-created_at", "-pk")
    if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP:
        pending_dues = rows.filter(status=Payment.Status.PENDING).first()
        if pending_dues:
            return pending_dues
    return rows.first()

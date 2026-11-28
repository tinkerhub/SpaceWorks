"""Booking charging boundary; payment failures never affect confirmation."""

import logging

from django.db import IntegrityError, transaction

from apps.payments.availability import online_payments_enabled
from apps.payments.models import MakerspacePaymentSettings, Payment
from apps.payments.refunds import release_for_cancelled_subject
from apps.payments.services import create_checkout, create_payment

logger = logging.getLogger(__name__)


def create_for_confirmed_booking(booking, actor):
    try:
        space = booking.space
        makerspace = space.makerspace
        member = booking.member
        if (
            member is None
            or space.payment_amount <= 0
            or not online_payments_enabled(makerspace, "bookings")
        ):
            return None
        payment = _get_or_create(booking, actor or member)
        if payment.status == Payment.Status.PENDING:
            _schedule_checkout(payment)
        return payment
    except Exception:
        # Never fails the booking workflow, but must not vanish without a trace either:
        # the charge simply does not exist and staff would otherwise never learn why.
        logger.exception("booking_payment_creation_failed", extra={"booking_id": booking.pk})
        return None


def _get_or_create(booking, created_by):
    lookup = {
        "makerspace": booking.space.makerspace,
        "subject_type": Payment.SubjectType.BOOKING,
        "subject_id": booking.pk,
    }
    existing = Payment.objects.filter(**lookup).first()
    if existing is not None:
        return existing
    currency = MakerspacePaymentSettings.for_makerspace(
        booking.space.makerspace
    ).default_currency
    try:
        with transaction.atomic():
            return create_payment(
                **lookup,
                member=booking.member,
                amount=booking.space.payment_amount,
                currency=currency,
                created_by=created_by,
                subject_label=booking.space.name,
            )
    except IntegrityError:
        return Payment.objects.get(**lookup)


def _schedule_checkout(payment):
    def create_safely():
        try:
            create_checkout(payment)
        except Exception:
            pass

    transaction.on_commit(create_safely)


def cancel_for_booking(booking, actor):
    """Cancel a pending charge, or mark a settled one refund-owed (never a gateway refund)."""
    try:
        with transaction.atomic():
            return release_for_cancelled_subject(
                makerspace=booking.space.makerspace,
                subject_type=Payment.SubjectType.BOOKING,
                subject_id=booking.pk,
                actor=actor,
                reason="booking_cancelled",
            )
    except Exception:
        logger.exception("booking_payment_cancellation_failed", extra={"booking_id": booking.pk})
        return None

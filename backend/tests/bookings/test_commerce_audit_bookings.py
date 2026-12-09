from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.audit.models import AuditLog
from apps.bookings import services_bookings
from apps.bookings.models import BookableSpace, Booking
from apps.payments.models import Payment
from apps.payments.recovery import RELEASE_FAILED
from apps.payments.recovery_retry import retry_followup
from tests.payments.test_track3_booking_event_charging import bookable, create_booking, enable_payments, member_with_phone
from tests.return_helpers import make_space


pytestmark = pytest.mark.django_db


def test_public_submission_rechecks_visibility_on_the_locked_space():
    space = make_space("booking-visibility-lock")
    member = member_with_phone("booking-visibility-owner", space)
    stale = bookable(space)
    BookableSpace.objects.filter(pk=stale.pk).update(is_public=False)
    starts_at = timezone.now() + timedelta(hours=2)

    with pytest.raises(NotFound):
        services_bookings.create_booking(
            stale, member=member, actor=member, public_submission=True,
            starts_at=starts_at, ends_at=starts_at + timedelta(hours=1),
        )

    assert not Booking.objects.filter(space=stale).exists()


def test_pending_public_retry_reuses_booking_and_audits_reserved_interval():
    space = make_space("booking-pending-retry")
    member = member_with_phone("booking-retry-owner", space)
    room = bookable(space, approval_mode=BookableSpace.ApprovalMode.APPROVE)
    starts_at = timezone.now() + timedelta(hours=2)
    ends_at = starts_at + timedelta(hours=1)
    options = dict(
        member=member, actor=member, public_submission=True,
        starts_at=starts_at, ends_at=ends_at,
    )

    first = services_bookings.create_booking(room, **options)
    second = services_bookings.create_booking(room, **options)

    assert first.pk == second.pk and first.status == Booking.Status.PENDING
    audit = AuditLog.objects.get(action="booking.created", target_id=str(first.pk))
    assert audit.meta["space_id"] == room.pk
    assert audit.meta["after"] == {
        "status": Booking.Status.PENDING, "starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat(),
    }


def test_failed_booking_payment_release_can_be_recovered_once():
    space = make_space("booking-payment-recovery")
    enable_payments(space, "bookings")
    member = member_with_phone("booking-recovery-owner", space)
    booking = create_booking(bookable(space), member)
    row = Payment.objects.get(makerspace=space, subject_type=Payment.SubjectType.BOOKING, subject_id=booking.pk)

    with patch("apps.payments.recovery.release_for_cancelled_subject", side_effect=RuntimeError("charge write failed")):
        assert services_bookings.cancel_booking(booking, actor=member).status == Booking.Status.CANCELLED
    row.refresh_from_db()
    assert row.status == Payment.Status.PENDING
    failure = AuditLog.objects.get(action=RELEASE_FAILED, target_id=str(booking.pk), makerspace=space)

    assert str(retry_followup(failure.pk)) == str(row.pk)
    assert str(retry_followup(failure.pk)) == str(row.pk)
    row.refresh_from_db()
    assert row.status == Payment.Status.CANCELED
    assert AuditLog.objects.filter(action="payment.canceled", target_id=str(row.pk)).count() == 1

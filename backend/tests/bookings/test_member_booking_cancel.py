"""Members cancel their own future bookings; money follows the refund-owed rule."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.bookings.models import Booking
from apps.payments.models import Payment
from apps.payments.reconciliation import mark_offline
from tests.bookings.test_admin_api import client_for, grant, user
from tests.payments.test_track3_booking_event_charging import (
    bookable, create_booking, enable_payments, member_with_phone,
)
from tests.return_helpers import make_space

pytestmark = pytest.mark.django_db


def cancel_url(makerspace, booking):
    return reverse(
        "member-booking-cancel", kwargs={"makerspace_id": makerspace.pk, "pk": booking.pk},
    )


def charge_for(booking):
    return Payment.objects.get(subject_type=Payment.SubjectType.BOOKING, subject_id=booking.pk)


def setup(slug, *, approval_mode="instant"):
    makerspace = make_space(slug)
    enable_payments(makerspace, "bookings")
    member = member_with_phone(f"{slug}-member", makerspace)
    booking = create_booking(bookable(makerspace, approval_mode=approval_mode), member)
    return makerspace, member, booking


def test_member_cancels_confirmed_future_booking_and_its_pending_charge():
    makerspace, member, booking = setup("member-cancel-pending")
    assert charge_for(booking).status == Payment.Status.PENDING

    response = client_for(member).post(cancel_url(makerspace, booking))

    assert response.status_code == 200 and response.data == {"status": "cancelled"}
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CANCELLED
    assert charge_for(booking).status == Payment.Status.CANCELED
    entry = AuditLog.objects.get(action="booking.cancelled")
    assert entry.actor == member and entry.meta["cancelled_by"] == "member"


def test_member_withdraws_a_pending_request():
    makerspace, member, booking = setup("member-cancel-request", approval_mode="approve")
    assert booking.status == Booking.Status.PENDING
    assert client_for(member).post(cancel_url(makerspace, booking)).status_code == 200
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CANCELLED


def test_cancelling_a_paid_booking_marks_refund_owed_and_repeat_is_409():
    makerspace, member, booking = setup("member-cancel-paid")
    manager = user("member-cancel-paid-manager")
    grant(manager, makerspace)
    mark_offline(charge_for(booking), manager)
    client = client_for(member)

    assert client.post(cancel_url(makerspace, booking)).status_code == 200
    assert client.post(cancel_url(makerspace, booking)).status_code == 409

    payment = charge_for(booking)
    assert payment.status == Payment.Status.PAID_OFFLINE
    assert payment.refund_due_at is not None and payment.refunded_at is None
    assert AuditLog.objects.filter(action="payment.refund_due").count() == 1


def test_started_bookings_and_other_peoples_bookings_are_refused():
    makerspace, member, booking = setup("member-cancel-guard")
    other = member_with_phone("member-cancel-guard-other", makerspace)
    assert client_for(other).post(cancel_url(makerspace, booking)).status_code == 404
    assert APIClient().post(cancel_url(makerspace, booking)).status_code == 401
    Booking.objects.filter(pk=booking.pk).update(starts_at=timezone.now() - timedelta(minutes=1))
    assert client_for(member).post(cancel_url(makerspace, booking)).status_code == 409
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED
    assert not AuditLog.objects.filter(action="booking.cancelled").exists()


def test_unexpected_body_is_refused():
    makerspace, member, booking = setup("member-cancel-body")
    response = client_for(member).post(cancel_url(makerspace, booking), {"status": "x"}, format="json")
    assert response.status_code == 400


def test_absent_with_bookings_module_off():
    makerspace, member, booking = setup("member-cancel-module-off")
    makerspace.enabled_modules = [key for key in makerspace.enabled_modules if key != "bookings"]
    makerspace.save(update_fields=["enabled_modules"])
    assert client_for(member).post(cancel_url(makerspace, booking)).status_code == 400
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED

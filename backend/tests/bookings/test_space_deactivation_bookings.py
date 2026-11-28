"""Deactivating a space can close its upcoming bookings through the booking workflow."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.bookings import services
from apps.bookings.models import Booking
from apps.payments.models import Payment
from tests.bookings.test_admin_api import client_for, grant, space, tenant, user
from tests.bookings.test_services import make_actor, make_makerspace, make_space

pytestmark = pytest.mark.django_db


def at(space_row, hours, status, email):
    start = timezone.now() + timedelta(hours=hours)
    return Booking.objects.create(
        space=space_row, name="Guest", email=email, phone="123",
        starts_at=start, ends_at=start + timedelta(hours=1), status=status,
    )


def charge(booking):
    member = user(f"payer-{booking.pk}")
    return Payment.objects.create(
        makerspace=booking.space.makerspace,
        subject_type=Payment.SubjectType.BOOKING,
        subject_id=booking.pk,
        member=member,
        amount=Decimal("5.00"),
        currency="usd",
        created_by=member,
    )


def rows(target):
    return {
        "pending": at(target, 5, Booking.Status.PENDING, "pending@example.com"),
        "confirmed": at(target, 8, Booking.Status.CONFIRMED, "confirmed@example.com"),
        "running": at(target, -0.5, Booking.Status.CONFIRMED, "running@example.com"),
        "past": at(target, -5, Booking.Status.CONFIRMED, "past@example.com"),
    }


def test_closing_future_bookings_rejects_pending_cancels_confirmed_and_their_charges():
    actor = make_actor()
    target = make_space(make_makerspace("deactivate-close"), actor)
    bookings = rows(target)
    pending_charge = charge(bookings["confirmed"])

    services.deactivate_space(target, actor=actor, close_future_bookings=True)

    status = {key: Booking.objects.get(pk=row.pk).status for key, row in bookings.items()}
    assert status == {
        "pending": Booking.Status.REJECTED,
        "confirmed": Booking.Status.CANCELLED,
        "running": Booking.Status.CONFIRMED,
        "past": Booking.Status.CONFIRMED,
    }
    pending_charge.refresh_from_db()
    assert pending_charge.status == Payment.Status.CANCELED
    audit = AuditLog.objects.get(action="booking.space_deactivated")
    assert audit.meta["rejected_booking_ids"] == [bookings["pending"].pk]
    assert audit.meta["cancelled_booking_ids"] == [bookings["confirmed"].pk]
    assert audit.meta["remaining_future_booking_count"] == 0
    assert {"booking.rejected", "booking.cancelled"} <= set(
        AuditLog.objects.values_list("action", flat=True)
    )


def test_plain_deactivation_leaves_bookings_and_records_what_remains():
    actor = make_actor()
    target = make_space(make_makerspace("deactivate-leave"), actor)
    bookings = rows(target)

    services.deactivate_space(target, actor=actor)

    assert Booking.objects.get(pk=bookings["pending"].pk).status == Booking.Status.PENDING
    assert Booking.objects.get(pk=bookings["confirmed"].pk).status == Booking.Status.CONFIRMED
    audit = AuditLog.objects.get(action="booking.space_deactivated")
    assert audit.meta["remaining_future_booking_count"] == 2
    assert audit.meta["rejected_booking_ids"] == audit.meta["cancelled_booking_ids"] == []


def test_deactivate_endpoint_accepts_the_option_and_rejects_unknown_fields():
    makerspace = tenant("deactivate-api")
    manager = user("deactivate-api-manager")
    grant(manager, makerspace)
    target = space(makerspace)
    upcoming = at(target, 6, Booking.Status.CONFIRMED, "upcoming@example.com")
    url = reverse("admin-bookable-space-deactivate", kwargs={"pk": target.pk})

    unknown = client_for(manager).post(url, {"cancel_everything": True}, format="json")
    response = client_for(manager).post(url, {"close_future_bookings": True}, format="json")

    assert unknown.status_code == 400
    assert response.status_code == 200
    assert response.data["is_active"] is False
    upcoming.refresh_from_db()
    assert upcoming.status == Booking.Status.CANCELLED

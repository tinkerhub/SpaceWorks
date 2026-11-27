"""A deactivated space can be brought back (deliberately reverses "never reactivate")."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.bookings import services
from apps.bookings.exceptions import BookingInvalidTransition
from apps.bookings.models import Booking
from tests.bookings.test_admin_api import booking, client_for, grant, space, tenant, user

pytestmark = pytest.mark.django_db


def reactivate_url(target):
    return reverse("admin-bookable-space-reactivate", kwargs={"pk": target.pk})


def test_staff_reactivate_a_space_and_closed_bookings_stay_closed():
    makerspace, manager = tenant("reactivate"), user("reactivate-manager")
    grant(manager, makerspace)
    target = space(makerspace)
    future = booking(target, starts_at=timezone.now() + timedelta(days=1), status=Booking.Status.CONFIRMED)
    services.deactivate_space(target, actor=manager, close_future_bookings=True)

    response = client_for(manager).post(reactivate_url(target))

    assert response.status_code == 200 and response.data["is_active"] is True
    future.refresh_from_db()
    assert future.status == Booking.Status.CANCELLED
    entry = AuditLog.objects.get(action="booking.space_reactivated")
    assert entry.actor == manager and entry.makerspace == makerspace
    # Usable again: edits are accepted once more.
    services.update_space(target, actor=manager, name="Back")


def test_reactivating_an_active_space_is_a_conflict():
    makerspace, manager = tenant("reactivate-active"), user("reactivate-active-manager")
    grant(manager, makerspace)
    target = space(makerspace)
    assert client_for(manager).post(reactivate_url(target)).status_code == 409
    with pytest.raises(BookingInvalidTransition):
        services.reactivate_space(target, actor=manager)


def test_reactivation_is_scoped_and_absent_with_bookings_off():
    makerspace, manager = tenant("reactivate-scope"), user("reactivate-scope-manager")
    foreign = user("reactivate-foreign")
    grant(manager, makerspace)
    grant(foreign, tenant("reactivate-elsewhere"))
    target = space(makerspace, is_active=False)
    assert client_for(foreign).post(reactivate_url(target)).status_code == 404
    makerspace.enabled_modules = [key for key in makerspace.enabled_modules if key != "bookings"]
    makerspace.save(update_fields=["enabled_modules"])
    assert client_for(manager).post(reactivate_url(target)).status_code == 400
    target.refresh_from_db()
    assert target.is_active is False

"""What the TinkerSpace Kochi console and public site can reach on the live profile.

Every staff role signs in to a console whose makerspace row carries none of the switched-off
programme (events, bookings, members, payments), so the console renders none of those tabs;
the staff and public endpoints of that programme refuse, naming their module; the dashboard
and report catalogue show only what the installed modules can answer; and a full working
day on this profile leaves no event, booking, membership-request, payment, presence or
organization row behind -- none of it is a hidden dependency of lending or machines.
"""

import pytest
from django.urls import reverse

from apps.bookings.models import BookableSpace, Booking
from apps.checkin.models import CheckinIdentity
from apps.events.models import Event
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.models import MembershipRequest
from apps.operations.report_registry import REPORT_DEFINITIONS
from apps.organizations.models import Organization
from apps.payments.models import MakerspacePaymentSettings, Payment
from apps.presence.models import PresenceSession
from tests.deployment_profiles.tinkerspace import (
    OFF_MODULES,
    OFF_PROGRAMME_TABS,
    crew,
    roster,
    submit_checked_in,
)
from tests.inventory_edit_flows.helpers import API, quantity_product
from tests.return_helpers import authenticated_client

pytestmark = pytest.mark.django_db


def _console_tabs(makerspace_row):
    """The off-programme tabs `staffTabs.ts` would render for this makerspace row."""
    modules = set(makerspace_row["enabled_modules"])
    return {tab for tab, module in OFF_PROGRAMME_TABS.items() if module in modules}


def test_every_staff_role_signs_in_to_a_console_without_the_off_programme(tinkerspace):
    space = tinkerspace
    team = crew(space)
    roles = {
        "space_manager": team.space_manager,
        "inventory_manager": team.inventory_manager,
        "machine_manager": team.machine_manager,
        "handover": team.desk,
    }
    for name, user in roles.items():
        client = authenticated_client(user)
        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200, (name, me.data)
        assert space.pk in {row["id"] for row in me.data["makerspaces"]}, name

        listed = client.get(f"{API}/makerspaces")
        assert listed.status_code == 200, (name, listed.data)
        row = next(row for row in listed.data if row["id"] == space.pk)
        assert not OFF_MODULES & set(row["enabled_modules"]), (name, row["enabled_modules"])
        assert _console_tabs(row) == set(), name


def test_off_programme_endpoints_refuse_by_naming_their_module(tinkerspace):
    space = tinkerspace
    manager = authenticated_client(crew(space).space_manager)

    refusals = {
        "events": manager.get(reverse("admin-event-list-create", args=[space.pk])),
        "bookings": manager.get(reverse("admin-bookable-space-list-create", args=[space.pk])),
        "membership": manager.post(reverse("public-membership-request", args=[space.slug]), {}, format="json"),
        "payments": manager.patch(
            reverse("admin-makerspace-payment-settings", args=[space.pk]),
            {"default_currency": "eur"}, format="json",
        ),
    }

    for module, response in refusals.items():
        assert response.status_code >= 400, (module, response.status_code, response.data)
        assert module in str(response.data), (module, response.data)
    assert not MakerspacePaymentSettings.objects.filter(makerspace=space).exists()


def test_dashboard_and_reports_cover_the_profile_and_nothing_else(tinkerspace):
    space = tinkerspace
    manager = authenticated_client(crew(space).space_manager)
    product = quantity_product(space, name="Multimeter", total=3)
    with roster():
        assert submit_checked_in(space, [(product, 1)]).status_code == 201

    dashboard = manager.get(f"{API}/makerspace/{space.pk}/dashboard")
    assert dashboard.status_code == 200, dashboard.data
    assert dashboard.data["scope_mode"] == "full"
    assert dashboard.data["pending_requests"] == 1
    assert "pending_payments" not in dashboard.data
    # Counters of installed modules are present (off means absent, on means present).
    assert {"pending_prints", "stocktakes_awaiting_approval", "maintenance_overdue"} <= set(dashboard.data)

    catalog = manager.get(f"{API}/makerspace/{space.pk}/reports/catalog")
    assert catalog.status_code == 200, catalog.data
    rows = catalog.data["results"]
    assert "most-lent" in {row["key"] for row in rows}
    off_prefixes = tuple(f"{module}_" for module in OFF_MODULES)
    for row in rows:
        assert not OFF_MODULES & set(row["required_modules"]), row["key"]
        assert not [field for field in row["fields"] if str(field).startswith(off_prefixes)], row["key"]

    assert manager.get(f"{API}/makerspace/{space.pk}/analytics/summary").status_code == 200
    assert manager.get(f"{API}/makerspace/{space.pk}/reports/most-lent/export").status_code == 200
    for definition in REPORT_DEFINITIONS:
        if OFF_MODULES & set(definition.required_modules):
            response = manager.get(f"{API}/makerspace/{space.pk}/analytics/{definition.key}")
            assert response.status_code in (400, 404), (definition.key, response.status_code)


def test_a_working_day_leaves_no_off_programme_rows_behind(tinkerspace):
    """Submit, review and accept on the live profile, then read the off-programme tables
    directly: a hidden dependency would show up as a row written behind the scenes."""
    space = tinkerspace
    team = crew(space)
    product = quantity_product(space, name="Logic analyser", total=2)
    with roster():
        submitted = submit_checked_in(space, [(product, 1)])
    assert submitted.status_code == 201, submitted.data
    request = HardwareRequest.objects.get(public_token=submitted.data["public_token"])
    item = request.items.get()
    accepted = authenticated_client(team.space_manager).post(
        f"{API}/requests/{request.pk}/accept",
        {"accepted_quantities": [{"item_id": item.pk, "quantity": 1}]}, format="json",
    )
    assert accepted.status_code == 200, accepted.data

    # The check-in principal is the one row a working day here legitimately mints.
    assert CheckinIdentity.objects.filter(makerspace=space).count() == 1
    for model in (Event, BookableSpace, Booking, MembershipRequest, Payment, PresenceSession, Organization):
        assert not model.objects.exists(), model.__name__

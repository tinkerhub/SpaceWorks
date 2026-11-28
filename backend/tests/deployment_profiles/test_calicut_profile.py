"""TinkerSpace Calicut's live profile, end to end through the HTTP API.

Account-required borrowing (no account-less form, no check-in gate) runs from a signed-in
member's request through accept, issue and return; a priced machine job on a space with
`payments` on and no online provider raises one counter-settlement charge, which the
staff Payments list serves in the standing paginated shape and which can be settled but
never marked refunded (only a cancelled paid booking/registration owes a refund, and this
space has neither); and the events/bookings/membership programme stays refused, leaving
no row of it behind. See `tinkerspace_calicut.py` for where the module set comes from.
"""

from decimal import Decimal

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.bookings.models import BookableSpace, Booking
from apps.checkin.models import CheckinIdentity
from apps.events.models import Event
from apps.hardware_requests.models import HardwareRequest
from apps.machines.models import MachineServiceRequest
from apps.makerspaces.models import MembershipRequest
from apps.organizations.models import Organization
from apps.payments.models import Payment
from apps.presence.models import PresenceSession
from tests.deployment_profiles.tinkerspace import (
    OFF_PROGRAMME_TABS,
    check,
    crew,
    lookup,
    register_machine,
    roster,
    run_job,
    scope_machine_manager_to,
    staff,
    submit_anonymous,
    submit_checked_in,
)
from tests.deployment_profiles.tinkerspace_calicut import (
    CALICUT_MODULES,
    CALICUT_OFF,
    payments_url,
    signed_in_member,
    submit_as,
)
from tests.inventory_edit_flows.helpers import API, accept, issue, quantity_product, return_request
from tests.return_helpers import authenticated_client

pytestmark = pytest.mark.django_db


def test_profile_is_account_required_with_payments_on(calicut):
    space = calicut
    boot = APIClient().get(f"/api/v1/bootstrap?slug={space.slug}")
    assert boot.status_code == 200, boot.data
    # Account-required policies emit no `request_access`, so the form asks for a sign-in.
    assert "request_access" not in boot.data["makerspace"]
    assert "checkin" not in boot.data["makerspace"]
    assert "payments" in boot.data["modules"]
    assert not CALICUT_OFF & set(boot.data["modules"])

    listed = authenticated_client(crew(space).space_manager).get(f"{API}/makerspaces")
    assert listed.status_code == 200, listed.data
    row = next(row for row in listed.data if row["id"] == space.pk)
    assert set(row["enabled_modules"]) == CALICUT_MODULES
    tabs = {tab for tab, module in OFF_PROGRAMME_TABS.items() if module in row["enabled_modules"]}
    assert tabs == {"payments"}


def test_signed_in_member_borrows_through_accept_issue_and_return(calicut):
    space = calicut
    team = crew(space)
    product = quantity_product(space, name="Servo tester", total=3)

    # Neither public shape opens borrowing here; the roster is never consulted.
    with roster() as fetch:
        contact = submit_anonymous(space, [(product, 1)])
        checkin = submit_checked_in(space, [(product, 1)])
        lookup_off = APIClient().post(reverse("checkin:lookup", args=[space.slug]), {"name": "Asha"},
                                      format="json")
        anonymous = submit_as(None, space, [(product, 1)])
    assert (contact.status_code, checkin.status_code, anonymous.status_code) == (401, 401, 401)
    assert lookup_off.status_code == 404
    fetch.assert_not_called()
    assert not HardwareRequest.objects.filter(makerspace=space).exists()

    member = signed_in_member(space)
    submitted = submit_as(member, space, [(product, 2)])
    assert submitted.status_code == 201, submitted.data
    token = submitted.data["public_token"]
    request = HardwareRequest.objects.get(public_token=token)
    assert (request.requester_id, request.checkin_identity_id) == (member.pk, None)
    mine = authenticated_client(member).get(reverse("hardware_requests:own-requests", args=[space.slug]))
    assert mine.status_code == 200, mine.data
    assert [(str(row["public_token"]), row["status"]) for row in mine.data["results"]] == [
        (str(token), "pending_approval")]
    check(product, total=3, available=3, reserved=0)

    item = request.items.get()
    assert accept(team.space_manager, request, item, 2).status_code == 200
    check(product, total=3, available=1, reserved=2)
    issued = issue(team.desk, request)
    assert issued.status_code == 200, issued.data
    check(product, total=3, available=1, reserved=0, issued=2)
    returned = return_request(team.desk, request, [{"item_id": item.pk, "returned": 2, "damaged": 0, "missing": 0}])
    assert returned.status_code == 200, returned.data
    assert lookup(token).data["status"] == HardwareRequest.Status.RETURNED
    check(product, total=3, available=3, issued=0)
    # Lending raises no charge even with `payments` on, and mints no check-in principal.
    assert not Payment.objects.filter(makerspace=space).exists()
    assert not CheckinIdentity.objects.exists()


def test_priced_machine_job_raises_one_counter_charge_and_no_refund(calicut):
    space = calicut
    manager = staff(space, "space_manager")
    operator = staff(space, "machine_manager")
    type_id, machine_id = register_machine(space, manager)
    scope_machine_manager_to(space, manager, type_id)
    priced = authenticated_client(manager).put(
        reverse("admin-machine-type-pricing-detail", args=[space.pk, type_id]),
        {"rate_per_unit": "0.00", "flat_fee": "50.00", "payment_enabled": True}, format="json",
    )
    assert priced.status_code == 200, priced.data

    submit_url = f"/api/v1/public/{space.slug}/machine-service-requests"
    body = {"machine_id": machine_id, "title": "Club stickers"}
    assert APIClient().post(submit_url, body, format="json").status_code == 401
    member = signed_in_member(space)
    submitted = authenticated_client(member).post(submit_url, body, format="json")
    assert submitted.status_code == 201, submitted.data
    job = MachineServiceRequest.objects.get(public_token=submitted.data["public_token"])
    run_job(operator, job, machine_id)
    job.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.COLLECTED

    # No online provider is configured, so completion raised a counter charge to settle.
    payment = Payment.objects.get(makerspace=space)
    assert (payment.subject_type, payment.subject_id) == (Payment.SubjectType.MACHINE_SERVICE_REQUEST, job.pk)
    assert (payment.status, payment.amount, payment.member_id) == (Payment.Status.PENDING, Decimal("50.00"), member.pk)

    desk = authenticated_client(manager)
    page = desk.get(payments_url(space))
    assert page.status_code == 200, page.data
    assert set(page.data) == {"count", "next", "previous", "results"}
    assert (page.data["count"], page.data["next"], page.data["previous"]) == (1, None, None)
    assert [(row["id"], row["status"], row["refund_due_at"]) for row in page.data["results"]] == [
        (payment.pk, "pending", None)]

    def assert_no_refund_reachable():
        owed = desk.get(payments_url(space), {"refund_owed": "true"})
        assert (owed.status_code, owed.data["count"]) == (200, 0), owed.data
        refunded = desk.post(payments_url(space, payment, "mark-refunded"))
        assert refunded.status_code == 409, refunded.data
        assert "refund_not_due" in str(refunded.data)

    assert_no_refund_reachable()  # pending: nothing was paid, so nothing is owed back
    settled = desk.post(payments_url(space, payment, "mark-offline"))
    assert settled.status_code == 200, settled.data
    assert settled.data["status"] == Payment.Status.PAID_OFFLINE
    assert_no_refund_reachable()  # paid: a machine job is never cancelled into a refund
    payment.refresh_from_db()
    assert payment.status == Payment.Status.PAID_OFFLINE
    assert (payment.refund_due_at, payment.refunded_at) == (None, None)
    assert Payment.objects.filter(makerspace=space).count() == 1


def test_events_bookings_and_membership_stay_refused_and_write_nothing(calicut):
    space = calicut
    team = crew(space)
    manager = authenticated_client(team.space_manager)

    refusals = {
        "events": manager.get(reverse("admin-event-list-create", args=[space.pk])),
        "bookings": manager.get(reverse("admin-bookable-space-list-create", args=[space.pk])),
        "membership": manager.post(reverse("public-membership-request", args=[space.slug]), {}, format="json"),
    }
    for module, response in refusals.items():
        assert response.status_code >= 400, (module, response.status_code, response.data)
        assert module in str(response.data), (module, response.data)

    # A working day -- a borrow request accepted -- writes none of that programme's rows.
    product = quantity_product(space, name="Logic analyser", total=2)
    submitted = submit_as(signed_in_member(space), space, [(product, 1)])
    assert submitted.status_code == 201, submitted.data
    request = HardwareRequest.objects.get(public_token=submitted.data["public_token"])
    assert accept(team.space_manager, request, request.items.get(), 1).status_code == 200
    for model in (Event, BookableSpace, Booking, MembershipRequest, PresenceSession, Organization):
        assert not model.objects.exists(), model.__name__

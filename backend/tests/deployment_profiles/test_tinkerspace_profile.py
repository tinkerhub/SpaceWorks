"""TinkerSpace Kochi's live profile, end to end through the HTTP API: the module set and
the `checked_in` request policy, the public catalogue, the CHECK-IN borrow request (roster
lookup -> submit with the person's mid and typed name -> status lookup), the staff
lifecycle each role does on the live site (Pending -> accept -> issue -> damaged return ->
fix shelf), unit-tracked lending, direct handout and the inventory edit paths.

Every stock step is followed by `assert_invariant`. Nothing here may need `events`,
`bookings`, `membership`, `payments`, `member_accounts`, `mobile` or a presence session:
`test_tinkerspace_surfaces.py` proves those stay switched off, these tests prove the work
gets done without them. The check-in specific surfaces (account-less refusal, roster
outcomes, self-checkout) are in `test_tinkerspace_checkin.py`. See `tinkerspace.py` for
where the module set and the policy come from.
"""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.checkin.models import CheckinIdentity
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.inventory.models import InventoryAsset, InventoryProduct, PublicAvailabilityMode, TrackingMode
from apps.makerspaces.request_access import CHECKED_IN, effective_policy
from apps.presence.models import PresenceSession
from tests.deployment_profiles.tinkerspace import (
    CHECKIN_SPACE_ID,
    EXPECTED_MODULES,
    MID,
    OFF_MODULES,
    check,
    checkin_lookup,
    crew,
    lookup,
    roster,
    staff,
    submit_checked_in,
    walk_in_borrower,
)
from tests.inventory_edit_flows.helpers import (
    API,
    accept,
    adjust,
    convert_to_quantity,
    convert_to_units,
    direct_return,
    generate_units,
    issue,
    patch_product,
    quantity_product,
    retire_unit,
    return_request,
    set_available,
    shelf,
    unit_qr,
    units,
)
from tests.return_helpers import authenticated_client, make_issue_evidence, make_product

pytestmark = pytest.mark.django_db
A = InventoryAsset.Status
PUBLIC = "/api/v1/public"


def test_profile_is_the_live_module_set_with_checked_in_requests(tinkerspace):
    space = tinkerspace
    assert set(space.enabled_modules) == EXPECTED_MODULES
    assert (space.public_request_mode, space.checkin_space_id) == ("checked_in", CHECKIN_SPACE_ID)
    assert effective_policy(space) == CHECKED_IN
    assert space.public_inventory_enabled
    assert "inventory.self_checkout" in space.enabled_features
    assert not [key for key in space.enabled_features if key.startswith(("payments.", "events.", "mobile."))]

    boot = APIClient().get(f"/api/v1/bootstrap?slug={space.slug}")
    assert boot.status_code == 200, boot.data
    # The public borrow form asks for a name and a roster match only when told the policy.
    assert boot.data["makerspace"]["request_access"] == CHECKED_IN
    assert boot.data["makerspace"]["checkin"]["purpose"] == "Working on a project"
    assert not OFF_MODULES & set(boot.data["modules"])


def test_public_catalogue_lists_details_and_labels_availability(tinkerspace):
    space = tinkerspace
    status_only = PublicAvailabilityMode.STATUS_ONLY
    make_product(space, name="Breadboard", public_availability_mode=status_only)
    make_product(space, name="Scope", total_quantity=10, available_quantity=2, damaged_quantity=8,
                 public_availability_mode=status_only)
    make_product(space, name="Hot air station", total_quantity=4, available_quantity=0, damaged_quantity=4,
                 public_availability_mode=status_only, storage_location="Cabinet B")
    exact = make_product(space, name="Jumper kit", total_quantity=8, available_quantity=8,
                         public_availability_mode=PublicAvailabilityMode.EXACT_COUNT, show_public_count=True)
    make_product(space, name="Secret", public_availability_mode=PublicAvailabilityMode.HIDDEN)
    private = make_product(space, name="Staff only", is_public=False)
    make_product(space, name="Retired kit", is_archived=True)

    listed = APIClient().get(f"{PUBLIC}/{space.slug}/inventory/")

    assert listed.status_code == 200, listed.data
    rows = {row["name"]: row for row in listed.data["results"]}
    assert set(rows) == {"Breadboard", "Scope", "Hot air station", "Jumper kit", "Secret"}
    assert rows["Breadboard"]["availability"] == {"mode": "status_only", "label": "Available"}
    assert rows["Scope"]["availability"] == {"mode": "status_only", "label": "Limited"}
    assert rows["Hot air station"]["availability"] == {"mode": "status_only", "label": "Unavailable"}
    exact_availability = rows["Jumper kit"]["availability"]
    assert (exact_availability["mode"], exact_availability["count"], exact_availability["label"]) == (
        "exact_count", 8, "Available")
    assert rows["Secret"]["availability"] is None
    assert not {"storage_location", "total_quantity", "damaged_quantity"} & set(rows["Hot air station"])

    detail = APIClient().get(f"{PUBLIC}/{space.slug}/inventory/{exact.pk}/")
    assert detail.status_code == 200, detail.data
    assert detail.data["availability"]["count"] == 8
    assert APIClient().get(f"{PUBLIC}/{space.slug}/inventory/{private.pk}/").status_code == 404


def test_checked_in_request_runs_lookup_submit_accept_issue_damaged_return_and_fix_shelf(tinkerspace):
    space = tinkerspace
    team = crew(space)
    product = quantity_product(space, name="Soldering iron", total=4)

    with roster() as fetch:
        # Step 1: the visitor types their name and picks themselves off the roster.
        found = checkin_lookup(space, "asha menon")
        assert found.status_code == 200, found.data
        assert [(row["mid"], row["eligible"]) for row in found.json()] == [(MID, True)]
        # Step 2: the request carries the chosen mid and the name as typed.
        submitted = submit_checked_in(space, [(product, 2)], name="  asha   MENON ")
    assert submitted.status_code == 201, submitted.data
    assert fetch.call_count == 2  # one lookup, one fresh re-verification on submit
    assert submitted.data["status"] == HardwareRequest.Status.PENDING_APPROVAL
    token = submitted.data["public_token"]
    request = HardwareRequest.objects.get(public_token=token)
    identity = CheckinIdentity.objects.get(makerspace=space)
    assert (request.requester_id, request.checkin_identity_id) == (identity.user_id, identity.pk)
    # The canonical roster name is stored; no contact details are collected at all.
    assert (request.requester_name, request.requester_contact_email) == ("Asha Menon", "")
    assert (request.checkin_project_name, request.checkin_verified_at is not None) == ("Line follower", True)
    # Step 3: the status page is the token -- no account, no roster call.
    assert lookup(token).data["status"] == "pending_approval"
    # The lookup is the token; nobody can enumerate by contact details.
    own = APIClient().get(reverse("hardware_requests:own-requests", args=[space.slug]))
    assert own.status_code == 401
    check(product, total=4, available=4, reserved=0)

    pending = authenticated_client(team.space_manager).get(f"{API}/makerspace/{space.pk}/pending-requests")
    assert pending.status_code == 200, pending.data
    assert [row["id"] for row in pending.data["results"]] == [request.pk]
    item = request.items.get()
    accepted = accept(team.space_manager, request, item, 2)
    assert accepted.status_code == 200, accepted.data
    check(product, total=4, available=2, reserved=2)
    assert lookup(token).data["status"] == "accepted"

    issued = issue(team.desk, request)
    assert issued.status_code == 200, issued.data
    check(product, total=4, available=2, reserved=0, issued=2)
    assert lookup(token).data["status"] == "issued"

    returned = return_request(team.desk, request, [{"item_id": item.pk, "returned": 1, "damaged": 1, "missing": 0}])
    assert returned.status_code == 200, returned.data
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.CLOSED_WITH_ISSUE
    assert lookup(token).data["status"] == "closed_with_issue"
    check(product, total=4, available=3, issued=0, damaged=1)

    # Damaged -> fix shelf -> back in stock, by the Inventory Manager.
    stock = team.inventory_manager
    assert adjust(stock, product, delta_damaged=-1, delta_available=1, reason="Bench check").status_code == 200
    assert shelf(stock, product, "shelve", 1).status_code == 200
    check(product, total=4, available=3, damaged=0, needs_fix=1)
    assert shelf(stock, product, "repair", 1).status_code == 200
    check(product, total=4, available=4, needs_fix=0)
    assert not PresenceSession.objects.exists()


def test_unit_tracked_item_is_requested_issued_by_qr_and_returned(tinkerspace):
    space = tinkerspace
    team = crew(space)
    created = authenticated_client(team.inventory_manager).post(
        f"{API}/makerspace/{space.pk}/inventory",
        {"name": "Oscilloscope", "tracking_mode": TrackingMode.INDIVIDUAL}, format="json",
    )
    assert created.status_code == 201, created.data
    product = InventoryProduct.objects.get(pk=created.data["id"])
    assert generate_units(team.inventory_manager, product, 2).status_code == 201
    check(product, total=2, available=2)

    with roster():
        submitted = submit_checked_in(space, [(product, 1)], ip="198.51.100.21")
    assert submitted.status_code == 201, submitted.data
    request = HardwareRequest.objects.get(public_token=submitted.data["public_token"])
    item = request.items.get()
    assert accept(team.inventory_manager, request, item, 1).status_code == 200
    check(product, total=2, available=1, reserved=1)

    lent = units(product, A.AVAILABLE)[0]
    issued = issue(team.desk, request, [unit_qr(lent).payload])
    assert issued.status_code == 200, issued.data
    check(product, total=2, available=1, reserved=0, issued=1)

    returned = return_request(team.desk, request, [{
        "item_id": item.pk, "returned": 1, "damaged": 0, "missing": 0,
        "assets": [{"asset_id": lent.pk, "outcome": "returned"}],
    }])
    assert returned.status_code == 200, returned.data
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.RETURNED
    check(product, total=2, available=2, issued=0)


def test_direct_handout_to_a_walk_in_needs_no_presence_session(tinkerspace):
    space = tinkerspace
    team = crew(space)
    product = quantity_product(space, name="Heat gun", total=3)
    person = walk_in_borrower(space)
    desk = authenticated_client(team.desk)

    handed = desk.post(f"{API}/makerspace/{space.pk}/direct-loans", {
        "borrower_id": person.pk, "evidence_id": make_issue_evidence(space, team.desk).pk,
        "items": [{"product_id": product.pk, "quantity": 1}],
    }, format="json")

    assert handed.status_code == 201, handed.data
    check(product, total=3, available=2, issued=1)
    assert desk.get(f"{API}/makerspace/{space.pk}/direct-loans").status_code == 200
    loan = PublicToolLoan.objects.get()
    item = loan.request.items.get()
    back = direct_return(team.desk, loan, [{"item_id": item.pk, "returned": 1, "damaged": 0}])
    assert back.status_code == 200, back.data
    check(product, total=3, available=3, issued=0)
    assert not PresenceSession.objects.exists()


def test_inventory_edit_paths_keep_the_invariant(tinkerspace):
    space = tinkerspace
    stock = staff(space, "inventory_manager")
    product = quantity_product(space, name="Bench PSU", total=5)

    assert adjust(stock, product, delta_available=1, reason="Found a spare").status_code == 200
    check(product, total=6, available=6)
    # "Set available" exactly as main's console sends it: a bare delta, no precondition.
    assert set_available(stock, product, 4).status_code == 200
    check(product, total=4, available=4)
    # The same edit carrying the expected_* precondition a newer console sends...
    body = {"delta_available": -1, "expected_available": 4, "expected_damaged": 0, "expected_lost": 0}
    assert adjust(stock, product, reason="Set available", **body).status_code == 200
    check(product, total=3, available=3)
    # ...and its repeat, which must change nothing.
    again = adjust(stock, product, reason="Set available", **body)
    assert again.status_code == 409, again.data
    assert again.data["code"] == "stale_count"
    check(product, total=3, available=3)

    assert patch_product(stock, product, {"is_archived": True}).status_code == 200
    names = {row["name"] for row in APIClient().get(f"{PUBLIC}/{space.slug}/inventory/").data["results"]}
    assert "Bench PSU" not in names
    assert patch_product(stock, product, {"is_archived": False}).status_code == 200
    check(product, total=3, available=3)

    assert convert_to_units(stock, product).status_code == 200
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.INDIVIDUAL
    check(product, total=3, available=3)
    added = generate_units(stock, product, 2, add_units=True)
    assert added.status_code == 201, added.data
    check(product, total=5, available=5)
    assert retire_unit(stock, units(product, A.AVAILABLE)[0]).status_code == 200
    check(product, total=4, available=4)
    assert convert_to_quantity(stock, product).status_code == 200
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.QUANTITY
    check(product, total=4, available=4)

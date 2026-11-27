"""Archived items: refused at acceptance, never stranded after it, kept in lending history.

Archiving is allowed while stock is reserved or out (it is safe): only the pending ->
accepted step refuses an archived line. A request accepted before the archive keeps
issuing and returning, reports keep its past loans, and the fix shelf still lists it.
"""

import pytest
from django.urls import reverse

from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset
from apps.makerspaces.models import Makerspace
from tests.inventory_edit_flows.helpers import (
    API,
    accept,
    assert_invariant,
    issue,
    patch_product,
    pending_request,
    quantity_product,
    retire_unit,
    return_request,
    shelf,
    unit_product,
    unit_qr,
    units,
)
from tests.return_helpers import authenticated_client, make_box, make_member, make_space

pytestmark = pytest.mark.django_db


def _archive(manager, product):
    assert patch_product(manager, product, {"is_archived": True}).status_code == 200


# --- 1. acceptance ----------------------------------------------------------------

def test_accepting_an_archived_line_is_refused_and_reserves_nothing():
    space = make_space("arch-accept")
    manager = make_member("arch-accept-sm", space)
    product = quantity_product(space, name="Retired scope", total=4)
    request, item = pending_request(space, product, 2)
    _archive(manager, product)
    before = assert_invariant(product)

    refused = accept(manager, request, item, 2)

    assert refused.status_code == 400, refused.data
    assert refused.data["code"] == "validation_error"
    assert "archived" in refused.data["detail"]
    assert assert_invariant(product) == before
    request.refresh_from_db()
    item.refresh_from_db()
    assert (request.status, item.accepted_quantity) == (HardwareRequest.Status.PENDING_APPROVAL, 0)


def test_an_archived_line_can_be_declined_while_the_rest_is_accepted():
    space = make_space("arch-decline")
    manager = make_member("arch-decline-sm", space)
    archived = quantity_product(space, name="Old meter", total=2)
    live = quantity_product(space, name="New meter", total=3)
    request, archived_line = pending_request(space, archived, 1)
    live_line = request.items.create(product=live, requested_quantity=2)
    _archive(manager, archived)

    response = authenticated_client(manager).post(
        f"{API}/requests/{request.pk}/accept",
        {"accepted_quantities": [{"item_id": archived_line.pk, "quantity": 0}, {"item_id": live_line.pk, "quantity": 2}]},
        format="json",
    )

    assert response.status_code == 200, response.data
    lines = {line["id"]: line for line in response.data["items"]}
    assert lines[archived_line.pk]["product_is_archived"] is True
    assert lines[live_line.pk]["product_is_archived"] is False
    assert assert_invariant(archived)["reserved_quantity"] == 0
    assert assert_invariant(live)["reserved_quantity"] == 2


def test_staff_request_list_flags_the_archived_line():
    space = make_space("arch-flag")
    manager = make_member("arch-flag-sm", space)
    product = quantity_product(space, name="Flagged", total=1)
    request, item = pending_request(space, product, 1)
    _archive(manager, product)

    pending = authenticated_client(manager).get(reverse("hardware_requests:pending-requests", args=[space.pk]))

    assert pending.status_code == 200, pending.data
    row = next(row for row in pending.data["results"] if row["id"] == request.pk)
    assert row["items"][0]["product_is_archived"] is True


def test_a_quantity_request_accepted_before_the_archive_still_issues_and_returns():
    space = make_space("arch-after-accept")
    manager = make_member("arch-after-accept-sm", space)
    product = quantity_product(space, name="Glue gun", total=3)
    request, item = pending_request(space, product, 2)
    assert accept(manager, request, item, 2).status_code == 200
    _archive(manager, product)

    assert issue(manager, request).status_code == 200
    assert assert_invariant(product)["issued_quantity"] == 2
    returned = return_request(manager, request, [{"item_id": item.pk, "returned": 2, "damaged": 0, "missing": 0}])

    assert returned.status_code == 200, returned.data
    current = assert_invariant(product)
    assert (current["available_quantity"], current["reserved_quantity"], current["issued_quantity"]) == (3, 0, 0)


def test_a_unit_request_accepted_before_the_archive_still_issues_and_returns():
    space = make_space("arch-after-accept-unit")
    manager = make_member("arch-after-accept-unit-sm", space)
    product = unit_product(space, count=2, name="Archived drill")
    request, item = pending_request(space, product, 1)
    assert accept(manager, request, item, 1).status_code == 200
    _archive(manager, product)

    unit = units(product, InventoryAsset.Status.AVAILABLE)[0]
    assert issue(manager, request, [unit_qr(unit).payload]).status_code == 200
    assert assert_invariant(product)["issued_quantity"] == 1
    returned = return_request(manager, request, [{
        "item_id": item.pk, "returned": 1, "damaged": 0, "missing": 0,
        "assets": [{"asset_id": unit.pk, "outcome": "returned"}],
    }])

    assert returned.status_code == 200, returned.data
    assert assert_invariant(product)["issued_quantity"] == 0


# --- 3. reports -------------------------------------------------------------------

def test_reports_keep_an_archived_items_loans_and_summary_loans_agree():
    space = make_space("arch-reports")
    manager = make_member("arch-reports-sm", space)
    product = quantity_product(space, name="Archived lathe tool", total=4)
    request, item = pending_request(space, product, 2)
    assert accept(manager, request, item, 2).status_code == 200
    assert issue(manager, request).status_code == 200
    _archive(manager, product)
    client = authenticated_client(manager)

    def rows(name):
        response = client.get(reverse(f"analytics-{name}", args=[space.id]))
        assert response.status_code == 200, response.data
        return response.data["rows"]

    assert rows("taken-items")[1:] == [["Archived lathe tool", 2]]
    assert rows("most-lent")[1:] == [["Archived lathe tool", 1, 2]]
    assert [row[1:] for row in rows("top-borrowers")[1:]] == [[1, 2]]
    summary = client.get(reverse("analytics-summary", args=[space.id])).data
    # The shelf figures leave the archived item out; the open loan is counted by both.
    assert (summary["products"], summary["available_quantity"]) == (0, 0)
    assert (summary["active_loans"], summary["issued_quantity"]) == (1, 2)


# --- 6. fix shelf and container contents ------------------------------------------

def test_fix_shelf_keeps_archived_items_and_marks_them():
    space = make_space("arch-shelf")
    manager = make_member("arch-shelf-sm", space)
    product = quantity_product(space, name="Broken clamp", total=3)
    assert shelf(manager, product, "shelve", 2).status_code == 200
    _archive(manager, product)

    listed = authenticated_client(manager).get(f"{API}/inventory/needs-fix?makerspace={space.pk}")

    assert listed.status_code == 200, listed.data
    assert [(row["name"], row["is_archived"]) for row in listed.data["results"]] == [("Broken clamp", True)]
    # Broken stock of an archived item can still be repaired or scrapped.
    assert shelf(manager, product, "scrap", 1).status_code == 200
    assert shelf(manager, product, "repair", 1).status_code == 200
    assert assert_invariant(product)["needs_fix_quantity"] == 0


def test_container_contents_leave_out_retired_units():
    space = make_space("arch-box")
    if "containers" not in (space.enabled_modules or []):
        space.enabled_modules = [*(space.enabled_modules or []), "containers"]
        Makerspace.objects.filter(pk=space.pk).update(enabled_modules=space.enabled_modules)
    manager = make_member("arch-box-sm", space)
    box = make_box(space, "Drill drawer")
    product = unit_product(space, count=2, name="Box drill")
    kept, retired = units(product)
    InventoryAsset.objects.filter(pk__in=[kept.pk, retired.pk]).update(box=box)
    assert retire_unit(manager, retired).status_code == 200
    assert_invariant(product)

    contents = authenticated_client(manager).get(reverse("container-contents", args=[box.pk]))

    assert contents.status_code == 200, contents.data
    assert [asset["id"] for asset in contents.data["assets"]] == [kept.pk]
    # The retired unit is still on record (history), just not in the box.
    assert InventoryAsset.objects.filter(pk=retired.pk, status=InventoryAsset.Status.RETIRED, box=box).exists()

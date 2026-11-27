"""Whole-life flows: create -> request -> accept -> (edits) -> issue -> return damaged ->
fix shelf -> back to stock -> convert tracking -> retire, with the invariant after each step
and each role doing the part of the job it holds."""

import pytest

from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from tests.handout_roles import make_handout_member
from tests.inventory_edit_flows.helpers import (
    API,
    accept,
    adjust,
    assert_invariant,
    convert_to_quantity,
    convert_to_units,
    generate_units,
    issue,
    make_inventory_manager,
    patch_product,
    pending_request,
    quantity_product,
    retire_unit,
    return_request,
    set_available,
    shelf,
    state,
    unit_fix,
    unit_qr,
    units,
)
from tests.return_helpers import authenticated_client, make_issue_evidence, make_member, make_space

pytestmark = pytest.mark.django_db
A = InventoryAsset.Status


def check(product, **expected):
    current = assert_invariant(product)
    for field, value in expected.items():
        assert current[f"{field}_quantity"] == value, (field, current)
    return current


def refused(response_code, product, call):
    before = state(product)
    response = call()
    assert response.status_code == response_code, response.data
    assert state(product) == before
    assert_invariant(product)


def test_quantity_item_full_lifecycle():
    space = make_space("life-qty")
    stock = make_inventory_manager("life-qty-im", space)
    desk = make_handout_member("life-qty-desk", space)

    created = authenticated_client(stock).post(
        f"{API}/makerspace/{space.pk}/inventory", {"name": "Bench PSU", "total_quantity": 4}, format="json",
    )
    assert created.status_code == 201, created.data
    product = InventoryProduct.objects.get(pk=created.data["id"])
    check(product, total=4, available=4)

    request, item = pending_request(space, product, 2)
    check(product, total=4, available=4, reserved=0)  # a pending request holds nothing
    assert accept(stock, request, item, 2).status_code == 200
    check(product, total=4, available=2, reserved=2)

    # While stock is reserved: anything that would eat it or re-back it is refused...
    refused(400, product, lambda: adjust(stock, product, delta_available=-3))
    refused(409, product, lambda: convert_to_units(stock, product))
    refused(409, product, lambda: patch_product(stock, product, {"tracking_mode": TrackingMode.INDIVIDUAL}))
    refused(400, product, lambda: shelf(stock, product, "shelve", 3))
    refused(403, product, lambda: adjust(desk, product, delta_available=1))
    # ...while details and the free part of the count stay editable.
    assert patch_product(stock, product, {"description": "30 V / 5 A"}).status_code == 200
    assert set_available(stock, product, 1).status_code == 200
    check(product, total=3, available=1, reserved=2)
    assert adjust(stock, product, delta_available=1, reason="Spare found").status_code == 200
    check(product, total=4, available=2, reserved=2)

    assert issue(desk, request).status_code == 200
    check(product, total=4, available=2, reserved=0, issued=2)
    refused(409, product, lambda: convert_to_units(stock, product))
    refused(400, product, lambda: adjust(stock, product, delta_available=-3))

    returned = return_request(desk, request, [{"item_id": item.pk, "returned": 1, "damaged": 1, "missing": 0}])
    assert returned.status_code == 200, returned.data
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.CLOSED_WITH_ISSUE
    check(product, total=4, available=3, issued=0, damaged=1)

    # Damaged -> fix shelf: quantity stock reaches the shelf from available.
    assert adjust(stock, product, delta_damaged=-1, delta_available=1, reason="Bench check").status_code == 200
    assert shelf(stock, product, "shelve", 1).status_code == 200
    check(product, total=4, available=3, damaged=0, needs_fix=1)
    assert shelf(stock, product, "repair", 1).status_code == 200
    check(product, total=4, available=4, needs_fix=0)

    assert convert_to_units(stock, product).status_code == 200
    check(product, total=4, available=4)
    assert retire_unit(stock, units(product, A.AVAILABLE)[0]).status_code == 200
    check(product, total=3, available=3)

    actions = set(AuditLog.objects.filter(makerspace=space).values_list("action", flat=True))
    assert {
        "inventory.created", "inventory.updated", "inventory.quantity_adjusted", "request.issued",
        "inventory.needs_fix_shelve", "inventory.needs_fix_repair", "inventory.converted_to_units",
        "asset.retired",
    } <= actions


def test_individual_item_full_lifecycle():
    space = make_space("life-unit")
    manager = make_member("life-unit-sm", space)

    created = authenticated_client(manager).post(
        f"{API}/makerspace/{space.pk}/inventory",
        {"name": "Oscilloscope", "tracking_mode": TrackingMode.INDIVIDUAL},
        format="json",
    )
    assert created.status_code == 201, created.data
    product = InventoryProduct.objects.get(pk=created.data["id"])
    check(product, total=0)
    assert generate_units(manager, product, 3).status_code == 201
    check(product, total=3, available=3)

    request, item = pending_request(space, product, 2)
    assert accept(manager, request, item, 2).status_code == 200
    check(product, total=3, available=1, reserved=2)

    refused(409, product, lambda: convert_to_quantity(manager, product))
    refused(400, product, lambda: adjust(manager, product, delta_available=1))
    # The one unheld unit may be retired; the next one is held for the accepted request.
    assert retire_unit(manager, units(product, A.AVAILABLE)[-1]).status_code == 200
    check(product, total=2, available=0, reserved=2)
    refused(409, product, lambda: retire_unit(manager, units(product, A.AVAILABLE)[0]))

    payloads = [unit_qr(unit).payload for unit in units(product, A.AVAILABLE)]
    assert issue(manager, request, payloads).status_code == 200
    check(product, total=2, reserved=0, issued=2)
    first, second = units(product, A.ISSUED)
    refused(409, product, lambda: retire_unit(manager, first))
    refused(400, product, lambda: unit_fix(manager, first, "shelve"))
    refused(400, product, lambda: authenticated_client(manager).patch(
        f"{API}/assets/{first.pk}", {"notes": "mid-loan edit"}, format="json"))

    returned = return_request(manager, request, [{
        "item_id": item.pk, "returned": 1, "damaged": 1, "missing": 0,
        "assets": [{"asset_id": first.pk, "outcome": "returned"}, {"asset_id": second.pk, "outcome": "damaged"}],
    }])
    assert returned.status_code == 200, returned.data
    check(product, total=2, available=1, issued=0, damaged=1)

    assert unit_fix(manager, second, "shelve").status_code == 200
    check(product, total=2, available=1, damaged=0, needs_fix=1)
    assert unit_fix(manager, second, "repair").status_code == 200
    check(product, total=2, available=2, needs_fix=0)

    assert convert_to_quantity(manager, product).status_code == 200
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.QUANTITY
    assert adjust(manager, product, delta_available=1, reason="Third scope bought").status_code == 200
    check(product, total=3, available=3)


def test_units_broken_at_handover_go_to_the_shelf_and_back():
    space = make_space("life-broken")
    manager = make_member("life-broken-sm", space)
    product = quantity_product(space, total=3)
    request, item = pending_request(space, product, 2)
    assert accept(manager, request, item, 2).status_code == 200

    evidence = make_issue_evidence(space, manager)
    response = authenticated_client(manager).post(f"{API}/requests/{request.pk}/issue", {
        "evidence_id": evidence.pk, "remark": "One was cracked.",
        "rejects": [{"item_id": item.pk, "broken": 1, "disposition": "needs_fix"}],
    }, format="json")

    assert response.status_code == 200, response.data
    check(product, total=3, available=1, reserved=0, issued=1, needs_fix=1)
    assert shelf(manager, product, "repair", 1).status_code == 200
    check(product, total=3, available=2, issued=1, needs_fix=0)


def test_archiving_an_item_mid_loan_does_not_strand_its_stock():
    space = make_space("life-archive")
    manager = make_member("life-archive-sm", space)
    product = quantity_product(space, total=3)
    request, item = pending_request(space, product, 1)
    assert accept(manager, request, item, 1).status_code == 200
    assert issue(manager, request).status_code == 200

    assert patch_product(manager, product, {"is_archived": True}).status_code == 200
    check(product, total=3, available=2, issued=1)
    returned = return_request(manager, request, [{"item_id": item.pk, "returned": 1, "damaged": 0, "missing": 0}])
    assert returned.status_code == 200, returned.data
    check(product, total=3, available=3, issued=0)
    assert patch_product(manager, product, {"is_archived": False}).status_code == 200
    check(product, total=3, available=3)

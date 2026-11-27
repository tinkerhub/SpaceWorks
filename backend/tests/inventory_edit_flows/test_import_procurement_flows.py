"""Bulk import and procurement receive both write stock into inventory. Import creates
items with every unit available and never rewrites an existing item's counts; receiving a
to-buy item tops up available stock through the adjustment ledger."""

import pytest

from apps.inventory.models import InventoryProduct, TrackingMode
from apps.operations.models import InventoryAdjustment
from apps.procurement.models import ToBuyItem
from tests.inventory_edit_flows.helpers import (
    API,
    REFUSED_EDITORS,
    accept,
    adjust,
    assert_invariant,
    convert_to_units,
    counts,
    issue,
    make_inventory_manager,
    make_role_user,
    pending_request,
    quantity_product,
    state,
)
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


def _import(user, space, step, rows):
    return authenticated_client(user).post(
        f"{API}/makerspace/{space.pk}/inventory/import/{step}", {"rows": rows}, format="json",
    )


def _row(name, total, **extra):
    return {"name": name, "total_quantity": str(total), "available_quantity": str(total), **extra}


# --- bulk import -------------------------------------------------------------------

def test_imported_items_start_consistent_and_a_reimport_never_rewrites_live_counts():
    space = make_space("import-flow")
    manager = make_inventory_manager("import-flow-im", space)

    created = _import(manager, space, "apply", [_row("Soldering iron", 4), _row("Helping hands", 2)])
    assert created.status_code == 200, created.data
    assert (created.data["created"], created.data["updated"]) == (2, 0)
    iron = InventoryProduct.objects.get(makerspace=space, name="Soldering iron")
    for product in InventoryProduct.objects.filter(makerspace=space):
        current = assert_invariant(product)
        assert current["available_quantity"] == current["total_quantity"]

    request, item = pending_request(space, iron, 2)
    assert accept(manager, request, item, 2).status_code == 200
    assert issue(manager, request).status_code == 200
    held = counts(iron)
    assert (held["issued_quantity"], held["available_quantity"]) == (2, 2)

    again = _import(manager, space, "apply", [_row("Soldering iron", 10, description="Temperature controlled")])
    assert again.status_code == 200, again.data
    assert again.data["updated"] == 1
    iron.refresh_from_db()
    assert iron.description == "Temperature controlled"
    assert assert_invariant(iron) == held

    # The adjust path still owns the count after an import.
    assert adjust(manager, iron, delta_available=6, reason="Second box arrived").status_code == 200
    assert assert_invariant(iron)["total_quantity"] == 10


def test_reimporting_an_individual_item_keeps_its_units_and_tracking():
    space = make_space("import-units")
    manager = make_member("import-units-sm", space)
    product = quantity_product(space, name="Laser meter", total=3)
    assert convert_to_units(manager, product).status_code == 200
    before = state(product)

    response = _import(manager, space, "apply", [_row("Laser meter", 8, storage_location="Cabinet 2")])

    assert response.status_code == 200, response.data
    after = state(product)
    assert after[1] == before[1]  # unit rows untouched
    assert {k: v for k, v in after[0].items() if k.endswith("_quantity")} == {
        k: v for k, v in before[0].items() if k.endswith("_quantity")
    }
    assert after[0]["tracking_mode"] == TrackingMode.INDIVIDUAL
    assert_invariant(product)


@pytest.mark.parametrize("kind", REFUSED_EDITORS)
def test_non_editors_cannot_preview_or_apply_an_import(kind):
    space = make_space("import-deny")
    user = make_role_user(kind, space)
    existing = quantity_product(space, name="Glue gun", total=2)
    before = state(existing)

    for step in ("preview", "apply"):
        response = _import(user, space, step, [_row("Glue gun", 9), _row("Smuggled item", 5)])
        assert response.status_code in (403, 404), (step, response.data)
    assert state(existing) == before
    assert not InventoryProduct.objects.filter(name="Smuggled item").exists()


# --- procurement -------------------------------------------------------------------

def _received(space, quantity):
    return ToBuyItem.objects.create(
        makerspace=space, kind=ToBuyItem.Kind.HARDWARE, name="Ordered stock",
        quantity=quantity, status=ToBuyItem.Status.RECEIVED,
    )


def _move(user, item, body):
    return authenticated_client(user).post(
        f"/api/v1/procurement/to-buy/{item.pk}/move-to-inventory", body, format="json",
    )


def test_receiving_into_an_item_with_stock_out_only_adds_available_stock():
    space = make_space("proc-topup")
    manager = make_inventory_manager("proc-topup-im", space)
    product = quantity_product(space, name="Breadboards", total=5)
    reserved, reserved_item = pending_request(space, product, 1)
    issued, issued_item = pending_request(space, product, 2)
    assert accept(manager, reserved, reserved_item, 1).status_code == 200
    assert accept(manager, issued, issued_item, 2).status_code == 200
    assert issue(manager, issued).status_code == 200

    response = _move(manager, _received(space, 4), {"mode": "topup", "product_id": product.pk, "quantity": 4})

    assert response.status_code == 200, response.data
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"]) == (9, 6)
    assert (current["reserved_quantity"], current["issued_quantity"]) == (1, 2)
    assert InventoryAdjustment.objects.filter(product=product, delta_available=4).count() == 1


def test_receiving_into_a_converted_item_is_refused_until_it_is_quantity_tracked_again():
    space = make_space("proc-units")
    manager = make_member("proc-units-sm", space)
    product = quantity_product(space, name="Power drill", total=2)
    assert convert_to_units(manager, product).status_code == 200
    item = _received(space, 3)
    before = state(product)

    refused = _move(manager, item, {"mode": "topup", "product_id": product.pk, "quantity": 3})

    assert refused.status_code == 400, refused.data
    assert state(product) == before
    item.refresh_from_db()
    assert item.moved_to_inventory_at is None and item.resulting_product_id is None


@pytest.mark.parametrize("kind", ["machine_manager", "member", "handout", "other_space_manager"])
def test_roles_without_inventory_authority_cannot_receive_stock(kind):
    space = make_space("proc-deny")
    user = make_role_user(kind, space)
    product = quantity_product(space, name="Wire spool", total=2)
    item = _received(space, 5)
    before = state(product)

    response = _move(user, item, {"mode": "topup", "product_id": product.pk, "quantity": 5})

    assert response.status_code in (403, 404), response.data
    assert state(product) == before
    item.refresh_from_db()
    assert item.moved_to_inventory_at is None

"""Count edits on a quantity item: add/remove, set available, move between buckets, the fix
shelf -- each audited and ledgered -- and every refusal leaving the counts untouched."""

import pytest

from apps.audit.models import AuditLog
from apps.inventory.models import InventoryAsset
from apps.operations.models import InventoryAdjustment
from tests.inventory_edit_flows.helpers import (
    accept,
    adjust,
    assert_invariant,
    generate_units,
    issue,
    make_inventory_manager,
    patch_product,
    pending_request,
    quantity_product,
    retire_unit,
    set_available,
    shelf,
    state,
    unit_product,
    units,
)
from tests.return_helpers import authenticated_client, make_member, make_product, make_space

pytestmark = pytest.mark.django_db


def _ledger(product):
    return list(
        InventoryAdjustment.objects.filter(product=product)
        .order_by("pk")
        .values_list("delta_available", "delta_damaged", "delta_lost", "reason")
    )


def test_add_then_remove_stock_moves_total_and_writes_one_ledger_row_and_audit_each():
    space = make_space("count-add-remove")
    manager = make_inventory_manager("count-add-remove-im", space)
    product = quantity_product(space, total=5)

    added = adjust(manager, product, delta_available=3, reason="Bought three")
    assert added.status_code == 200, added.data
    assert (added.data["total_quantity"], added.data["available_quantity"]) == (8, 8)
    removed = adjust(manager, product, delta_available=-2, reason="Two went to the bin")
    assert removed.status_code == 200, removed.data

    assert assert_invariant(product)["total_quantity"] == 6
    assert _ledger(product) == [(3, 0, 0, "Bought three"), (-2, 0, 0, "Two went to the bin")]
    logs = AuditLog.objects.filter(action="inventory.quantity_adjusted", target_id=str(product.pk)).order_by("pk")
    assert [(log.actor_id, log.meta["delta_available"], log.meta["reason"]) for log in logs] == [
        (manager.pk, 3, "Bought three"),
        (manager.pk, -2, "Two went to the bin"),
    ]


def test_set_available_only_touches_available_and_keeps_damaged_and_lost():
    space = make_space("count-set")
    manager = make_member("count-set-sm", space)
    product = make_product(space, total_quantity=9, available_quantity=6, damaged_quantity=2, lost_quantity=1)

    assert set_available(manager, product, 10).status_code == 200
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"]) == (13, 10)
    assert (current["damaged_quantity"], current["lost_quantity"]) == (2, 1)
    assert set_available(manager, product, 0).status_code == 200
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"]) == (3, 0)


@pytest.mark.parametrize(
    ("deltas", "after"),
    [
        ({"delta_available": -2, "delta_damaged": 2}, (3, 3, 1)),   # available -> damaged
        ({"delta_available": -1, "delta_lost": 1}, (4, 1, 2)),      # available -> lost
        ({"delta_damaged": -1, "delta_available": 1}, (6, 0, 1)),   # damaged repaired
        ({"delta_lost": -1, "delta_available": 1}, (6, 1, 0)),      # lost one found
        ({"delta_damaged": -1, "delta_lost": 1}, (5, 0, 2)),        # damaged written off as lost
    ],
)
def test_moving_units_between_buckets_keeps_the_total(deltas, after):
    space = make_space("count-move")
    manager = make_member("count-move-sm", space)
    product = make_product(space, total_quantity=7, available_quantity=5, damaged_quantity=1, lost_quantity=1)

    response = adjust(manager, product, reason="Moved", **deltas)

    assert response.status_code == 200, response.data
    current = assert_invariant(product)
    assert current["total_quantity"] == 7
    assert (current["available_quantity"], current["damaged_quantity"], current["lost_quantity"]) == after


@pytest.mark.parametrize(
    "body",
    [
        {"delta_available": -6, "reason": "Too many"},
        {"delta_damaged": -1, "reason": "No damaged stock"},
        {"delta_available": 0, "delta_damaged": 0, "delta_lost": 0, "reason": "Nothing"},
        {"delta_available": 1},
        {"delta_available": 1, "reason": "   "},
        {"delta_available": "two", "reason": "Not a number"},
    ],
)
def test_invalid_count_edits_are_refused_without_ledger_or_audit(body):
    space = make_space("count-invalid")
    manager = make_member("count-invalid-sm", space)
    product = quantity_product(space, total=5)
    before = state(product)

    response = authenticated_client(manager).post(
        f"/api/v1/admin/inventory/{product.pk}/adjust-quantity", body, format="json",
    )

    assert response.status_code == 400, response.data
    assert state(product) == before
    assert not InventoryAdjustment.objects.filter(product=product).exists()
    assert not AuditLog.objects.filter(action="inventory.quantity_adjusted").exists()


def test_count_edits_can_never_eat_reserved_or_issued_stock():
    space = make_space("count-committed")
    manager = make_member("count-committed-sm", space)
    product = quantity_product(space, total=6)
    reserved, reserved_item = pending_request(space, product, 2)
    issued, issued_item = pending_request(space, product, 2)
    assert accept(manager, reserved, reserved_item, 2).status_code == 200
    assert accept(manager, issued, issued_item, 2).status_code == 200
    assert issue(manager, issued).status_code == 200
    assert assert_invariant(product)["available_quantity"] == 2

    # Only the two units on the shelf can be removed; committed stock is out of reach.
    for body in ({"delta_available": -3}, {"delta_available": -2, "delta_damaged": -1}):
        before = state(product)
        assert adjust(manager, product, **body).status_code == 400
        assert state(product) == before
    assert set_available(manager, product, 0).status_code == 200
    current = assert_invariant(product)
    assert (current["total_quantity"], current["reserved_quantity"], current["issued_quantity"]) == (4, 2, 2)
    assert shelf(manager, product, "shelve", 1).status_code == 400  # nothing left on the shelf to move


def test_patch_cannot_set_any_count_and_rejects_the_whole_edit():
    space = make_space("count-patch")
    manager = make_member("count-patch-sm", space)
    product = quantity_product(space, total=5)
    before = state(product)

    for field in ("total_quantity", "available_quantity", "reserved_quantity", "issued_quantity",
                  "damaged_quantity", "lost_quantity"):
        response = patch_product(manager, product, {"name": "Renamed", field: 50})
        assert response.status_code == 400, (field, response.data)
        assert state(product) == before
    # needs_fix_quantity is read-only: silently ignored, never written.
    assert patch_product(manager, product, {"needs_fix_quantity": 9}).status_code == 200
    assert assert_invariant(product)["needs_fix_quantity"] == 0


def test_fix_shelf_shelve_repair_and_scrap_keep_the_invariant_and_audit_each_step():
    space = make_space("count-shelf")
    manager = make_inventory_manager("count-shelf-im", space)
    product = quantity_product(space, total=5)

    steps = [("shelve", 3, (2, 3, 5)), ("repair", 1, (3, 2, 5)), ("scrap", 1, (3, 1, 4))]
    for action, quantity, (available, needs_fix, total) in steps:
        response = shelf(manager, product, action, quantity)
        assert response.status_code == 200, (action, response.data)
        current = assert_invariant(product)
        assert (current["available_quantity"], current["needs_fix_quantity"], current["total_quantity"]) == (
            available, needs_fix, total,
        )
        assert AuditLog.objects.filter(action=f"inventory.needs_fix_{action}", actor=manager).exists()

    for action, quantity in (("repair", 2), ("scrap", 2), ("shelve", 4)):
        before = state(product)
        assert shelf(manager, product, action, quantity).status_code == 400, action
        assert state(product) == before


def test_individual_counts_refuse_the_quantity_path_and_move_only_through_units():
    space = make_space("count-units")
    manager = make_member("count-units-sm", space)
    product = unit_product(space, count=2)
    before = state(product)

    assert adjust(manager, product, delta_available=1).status_code == 400
    assert set_available(manager, product, 5).status_code == 400
    assert shelf(manager, product, "shelve", 1).status_code == 400
    assert state(product) == before
    assert not InventoryAdjustment.objects.filter(product=product).exists()

    assert generate_units(manager, product, 3).status_code == 201
    assert assert_invariant(product)["total_quantity"] == 5
    assert retire_unit(manager, units(product, InventoryAsset.Status.AVAILABLE)[0]).status_code == 200
    assert assert_invariant(product)["total_quantity"] == 4


def test_count_edits_on_an_archived_item_still_keep_the_invariant():
    space = make_space("count-archived")
    manager = make_member("count-archived-sm", space)
    product = quantity_product(space, total=4)
    assert patch_product(manager, product, {"is_archived": True}).status_code == 200

    # The API does not freeze an archived item's counts; whatever it allows must stay consistent.
    response = adjust(manager, product, delta_available=-1, reason="Archived clean-up")
    assert response.status_code in (200, 400), response.data
    assert assert_invariant(product)["total_quantity"] in (3, 4)
    assert patch_product(manager, product, {"is_archived": False}).status_code == 200
    assert_invariant(product)

"""Stocktake apply and stock transfers are the two batch paths that rewrite counts."""

import pytest

from apps.audit.models import AuditLog
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.makerspaces.models import MakerspaceMembership
from apps.operations.models import InventoryAdjustment, StocktakeSession, StockTransfer
from tests.inventory_edit_flows.helpers import (
    API,
    REFUSED_EDITORS,
    accept,
    assert_invariant,
    convert_to_units,
    make_inventory_manager,
    make_role_user,
    make_superadmin,
    pending_request,
    quantity_product,
    state,
    unit_product,
    units,
)
from tests.return_helpers import authenticated_client, make_box, make_member, make_product, make_space

pytestmark = pytest.mark.django_db


def _post(user, path, body=None):
    return authenticated_client(user).post(f"{API}/{path}", body or {}, format="json")


def _counted(counter, space, lines):
    created = _post(counter, f"makerspace/{space.pk}/stocktakes")
    assert created.status_code == 201, created.data
    stocktake_id = created.data["id"]
    for line in lines:
        counted = _post(counter, f"stocktakes/{stocktake_id}/count-lines", line)
        assert counted.status_code == 201, counted.data
    assert _post(counter, f"stocktakes/{stocktake_id}/complete").status_code == 200
    return stocktake_id


def _review(reviewer, stocktake_id):
    assert _post(reviewer, f"stocktakes/{stocktake_id}/approve").status_code == 200
    return _post(reviewer, f"stocktakes/{stocktake_id}/apply-adjustments")


# --- stocktake ---------------------------------------------------------------------

def test_stocktake_apply_rewrites_counted_buckets_through_the_ledger():
    space = make_space("st-flow")
    counter = make_inventory_manager("st-flow-im", space)
    reviewer = make_member("st-flow-sm", space)
    product = make_product(space, name="Calipers", total_quantity=6, available_quantity=5, damaged_quantity=1)
    stocktake_id = _counted(counter, space, [
        {"product_id": product.pk, "counted_quantity": 4, "condition": "available"},
        {"product_id": product.pk, "counted_quantity": 2, "condition": "damaged"},
    ])
    assert assert_invariant(product)["available_quantity"] == 5  # counting changes nothing yet

    applied = _review(reviewer, stocktake_id)

    assert applied.status_code == 200, applied.data
    assert applied.data["skipped_lines"] == []
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"], current["damaged_quantity"]) == (6, 4, 2)
    assert InventoryAdjustment.objects.filter(product=product, stocktake_id=stocktake_id).count() == 2
    assert AuditLog.objects.filter(action="stocktake.adjustments_applied", actor=reviewer).exists()


def test_stocktake_by_unit_marks_a_missing_unit_lost_and_counts_follow():
    space = make_space("st-unit")
    counter = make_inventory_manager("st-unit-im", space)
    reviewer = make_member("st-unit-sm", space)
    product = unit_product(space, count=2)
    present, missing = units(product)
    stocktake_id = _counted(counter, space, [
        {"asset_id": present.pk, "counted_quantity": 1, "condition": "available"},
        {"asset_id": missing.pk, "counted_quantity": 0, "condition": "available"},
    ])

    assert _review(reviewer, stocktake_id).status_code == 200

    missing.refresh_from_db()
    assert missing.status == InventoryAsset.Status.LOST
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"], current["lost_quantity"]) == (2, 1, 1)


def test_stocktake_line_counted_before_a_tracking_conversion_is_skipped_and_the_rest_applies():
    space = make_space("st-converted")
    counter = make_inventory_manager("st-converted-im", space)
    reviewer = make_member("st-converted-sm", space)
    product = quantity_product(space, total=4)
    other = quantity_product(space, name="Hot glue sticks", total=6)
    stocktake_id = _counted(counter, space, [
        {"product_id": product.pk, "counted_quantity": 2},
        {"product_id": other.pk, "counted_quantity": 5},
    ])
    assert convert_to_units(reviewer, product).status_code == 200
    before = state(product)

    assert _post(reviewer, f"stocktakes/{stocktake_id}/approve").status_code == 200
    applied = _post(reviewer, f"stocktakes/{stocktake_id}/apply-adjustments")

    # A quantity count is never written onto unit-backed buckets: that line is skipped
    # with a reason, and it does not hold back the other item's line.
    assert applied.status_code == 200, applied.data
    assert applied.data["status"] == StocktakeSession.Status.APPLIED
    skipped = applied.data["skipped_lines"]
    assert [line["product_id"] for line in skipped] == [product.pk]
    assert "unit tracking" in skipped[0]["reason"]
    assert state(product) == before
    assert_invariant(product)
    assert not InventoryAdjustment.objects.filter(product=product, stocktake_id=stocktake_id).exists()
    current = assert_invariant(other)
    assert (current["total_quantity"], current["available_quantity"]) == (5, 5)


@pytest.mark.parametrize("kind", REFUSED_EDITORS)
def test_non_editors_cannot_start_or_count_a_stocktake(kind):
    space = make_space("st-roles")
    user = make_role_user(kind, space)
    product = quantity_product(space, total=3)
    open_count = StocktakeSession.objects.create(makerspace=space)

    started = _post(user, f"makerspace/{space.pk}/stocktakes")
    counted = _post(user, f"stocktakes/{open_count.pk}/count-lines",
                    {"product_id": product.pk, "counted_quantity": 0})

    assert started.status_code in (403, 404), started.data
    assert counted.status_code in (403, 404), counted.data
    assert StocktakeSession.objects.filter(makerspace=space).count() == 1
    assert not open_count.lines.exists()
    assert assert_invariant(product)["available_quantity"] == 3


# --- transfers ---------------------------------------------------------------------

def _transfer(user, space, **body):
    return _post(user, f"makerspace/{space.pk}/stock-transfers", {"reason": "Rebalance", **body})


def test_superadmin_moves_available_stock_to_another_makerspace():
    source_space, destination_space = make_space("xfer-src"), make_space("xfer-dst")
    admin = make_superadmin("xfer-sa")
    product = quantity_product(source_space, name="Hot glue gun", total=5)

    moved = _transfer(admin, source_space, destination_makerspace_id=destination_space.pk,
                      lines=[{"product_id": product.pk, "quantity": 2}])

    assert moved.status_code == 201, moved.data
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"]) == (3, 3)
    received = InventoryProduct.objects.get(makerspace=destination_space, name="Hot glue gun")
    assert (assert_invariant(received)["total_quantity"], received.is_public) == (2, False)
    assert AuditLog.objects.filter(action="stock_transfer.applied", makerspace=source_space).exists()
    assert AuditLog.objects.filter(action="stock_transfer.received", makerspace=destination_space).exists()


@pytest.mark.parametrize("kind", ["space_manager", "inventory_manager", "member_of_both"])
def test_only_superadmin_may_transfer_across_makerspaces(kind):
    source_space, destination_space = make_space("xfer-deny"), make_space("xfer-deny-dst")
    if kind == "member_of_both":
        user = make_member("xfer-deny-both", source_space)
        MakerspaceMembership.objects.create(user=user, makerspace=destination_space,
                                            role=MakerspaceMembership.Role.SPACE_MANAGER)
    else:
        user = make_role_user(kind, source_space)
    product = quantity_product(source_space, total=5)
    before = state(product)

    response = _transfer(user, source_space, destination_makerspace_id=destination_space.pk,
                         lines=[{"product_id": product.pk, "quantity": 2}])

    assert response.status_code == 403, response.data
    assert state(product) == before
    assert not StockTransfer.objects.exists()
    assert not InventoryProduct.objects.filter(makerspace=destination_space).exists()


def test_cross_makerspace_transfer_cannot_take_reserved_stock_or_units():
    source_space, destination_space = make_space("xfer-held"), make_space("xfer-held-dst")
    admin = make_superadmin("xfer-held-sa")
    manager = make_member("xfer-held-sm", source_space)
    product = quantity_product(source_space, total=5)
    request, item = pending_request(source_space, product, 4)
    assert accept(manager, request, item, 4).status_code == 200
    tools = unit_product(source_space, count=2, name="Torque wrench")

    for line in ({"product_id": product.pk, "quantity": 2}, {"product_id": tools.pk, "quantity": 1},
                 {"asset_id": units(tools)[0].pk}):
        before = (state(product), state(tools))
        response = _transfer(admin, source_space, destination_makerspace_id=destination_space.pk, lines=[line])
        assert response.status_code == 400, (line, response.data)
        assert (state(product), state(tools)) == before
    assert not InventoryProduct.objects.filter(makerspace=destination_space).exists()
    assert_invariant(product)
    assert_invariant(tools)


def test_relocating_part_of_a_count_inside_a_makerspace_splits_it_without_losing_units():
    space = make_space("xfer-intra")
    manager = make_inventory_manager("xfer-intra-im", space)
    shelf_a, shelf_b = make_box(space, "Shelf A"), make_box(space, "Shelf B")
    product = quantity_product(space, total=5, box=shelf_a)

    moved = _transfer(manager, space, source_container_id=shelf_a.pk, destination_container_id=shelf_b.pk,
                      lines=[{"product_id": product.pk, "quantity": 2}])

    assert moved.status_code == 201, moved.data
    assert assert_invariant(product)["total_quantity"] == 3
    split = InventoryProduct.objects.get(makerspace=space, box=shelf_b)
    assert assert_invariant(split)["total_quantity"] == 2
    assert sum(p.total_quantity for p in InventoryProduct.objects.filter(makerspace=space)) == 5


@pytest.mark.parametrize("kind", ["machine_manager", "handout", "member", "other_space_manager"])
def test_non_editors_cannot_relocate_stock(kind):
    space = make_space("xfer-intra-deny")
    user = make_role_user(kind, space)
    shelf_a, shelf_b = make_box(space, "Shelf A"), make_box(space, "Shelf B")
    product = quantity_product(space, total=5, box=shelf_a)
    before = state(product)

    response = _transfer(user, space, source_container_id=shelf_a.pk, destination_container_id=shelf_b.pk,
                         lines=[{"product_id": product.pk, "quantity": 2}])

    assert response.status_code == 403, response.data
    assert state(product) == before
    assert InventoryProduct.objects.filter(makerspace=space).count() == 1

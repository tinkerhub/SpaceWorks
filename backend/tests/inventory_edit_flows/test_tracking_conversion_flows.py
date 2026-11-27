"""Quantity <-> individual conversion, end to end, and where the count can be edited after it.

The pain this pins: after "change quantity to individual" the count looked frozen. It is
not -- it moves through the unit path (generate / retire / per-unit status) -- and after
converting back the plain quantity adjust works again. Each step re-checks the buckets.
"""

import pytest

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.boxes.models import QrCode
from apps.hardware_requests.models import PublicToolLoan
from apps.inventory.models import InventoryAsset, TrackingMode
from apps.operations.models import InventoryAdjustment
from tests.inventory_edit_flows.helpers import (
    accept,
    adjust,
    assert_invariant,
    convert_to_quantity,
    convert_to_units,
    counts,
    direct_loan,
    direct_return,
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
    unit_product,
    unit_qr,
    units,
)
from tests.handout_roles import make_handout_member
from tests.return_helpers import make_member, make_product, make_space

pytestmark = pytest.mark.django_db
A = InventoryAsset.Status


def _expect(product, **expected):
    current = assert_invariant(product)
    for field, value in expected.items():
        assert current[f"{field}_quantity"] == value, (field, current)
    return current


def test_converted_item_changes_count_through_units_then_through_quantity_adjust_again():
    space = make_space("conv-flow")
    manager = make_inventory_manager("conv-flow-im", space)
    product = make_product(space, name="Multimeter", total_quantity=5, available_quantity=3,
                           damaged_quantity=1, lost_quantity=1)

    assert convert_to_units(manager, product).status_code == 200
    _expect(product, total=5, available=3, damaged=1, lost=1)

    refused = adjust(manager, product, delta_available=2, reason="Bought two")
    assert refused.status_code == 400
    assert "unit" in str(refused.data).lower()
    _expect(product, total=5, available=3)
    assert not InventoryAdjustment.objects.filter(product=product).exists()

    # Growing the count: the first five labels go to the converted (unlabelled) units.
    generated = generate_units(manager, product, 7)
    assert generated.status_code == 201, generated.data
    assert len(generated.data["assets"]) == 7
    _expect(product, total=7, available=5, damaged=1, lost=1)

    # Shrinking it: retire one unit for good.
    assert retire_unit(manager, units(product, A.AVAILABLE)[-1]).status_code == 200
    _expect(product, total=6, available=4)

    # A unit to the fix shelf moves between buckets without changing the total.
    assert unit_fix(manager, units(product, A.AVAILABLE)[0], "shelve").status_code == 200
    _expect(product, total=6, available=3, needs_fix=1)

    back = convert_to_quantity(manager, product)
    assert back.status_code == 200, back.data
    _expect(product, total=6, available=3, damaged=1, lost=1, needs_fix=1, reserved=0, issued=0)
    assert units(product) and {u.status for u in units(product)} == {A.RETIRED}

    assert adjust(manager, product, delta_available=3, reason="Bought three").status_code == 200
    _expect(product, total=9, available=6)
    assert set_available(manager, product, 2).status_code == 200
    _expect(product, total=5, available=2)
    assert shelf(manager, product, "repair", 1).status_code == 200
    _expect(product, total=5, available=3, needs_fix=0)

    # Retired rows are history: unit tracking can be switched on again.
    assert convert_to_units(manager, product).status_code == 200
    _expect(product, total=5, available=3, damaged=1, lost=1)
    assert len([u for u in units(product) if u.status != A.RETIRED]) == 5


def test_generating_right_after_conversion_labels_existing_units_before_adding_any():
    space = make_space("conv-label-first")
    manager = make_member("conv-label-first-sm", space)
    product = quantity_product(space, total=3)
    assert convert_to_units(manager, product).status_code == 200

    # Asking for 2 only labels 2 of the 3 converted units -- the count does not move.
    assert generate_units(manager, product, 2).status_code == 201
    _expect(product, total=3, available=3)
    labelled = QrCode.objects.filter(target_type=QrCode.TargetType.ASSET, status=QrCode.Status.ACTIVE,
                                     target_id__in=[u.pk for u in units(product)])
    assert labelled.count() == 2

    # The next request labels the last one and only then adds new stock.
    assert generate_units(manager, product, 3).status_code == 201
    _expect(product, total=5, available=5)


def test_add_units_right_after_conversion_adds_exactly_the_count_and_labels_every_unit():
    space = make_space("conv-add-units")
    manager = make_member("conv-add-units-sm", space)
    product = quantity_product(space, total=3)
    assert convert_to_units(manager, product).status_code == 200

    added = generate_units(manager, product, 2, add_units=True)

    assert added.status_code == 201, added.data
    # The three converted units are labelled on top of the two new ones.
    assert len(added.data["assets"]) == 5
    _expect(product, total=5, available=5)
    live = units(product)
    assert len(live) == 5
    labelled = QrCode.objects.filter(target_type=QrCode.TargetType.ASSET, status=QrCode.Status.ACTIVE,
                                     target_id__in=[u.pk for u in live])
    assert labelled.count() == 5
    entry = AuditLog.objects.get(action="asset_units.generated", target_id=str(product.pk))
    assert entry.meta == {"count": 2, "add_units": True, "labelled_existing": 3, "created": 2}

    # Once everything is labelled, add_units and the QR Tools call both just add stock.
    assert generate_units(manager, product, 1, add_units=True).status_code == 201
    _expect(product, total=6, available=6)
    assert generate_units(manager, product, 1).status_code == 201
    _expect(product, total=7, available=7)


def test_add_units_is_refused_without_manage_qr():
    space = make_space("conv-add-units-noqr")
    editor = make_handout_member(
        "conv-add-units-editor", space, slug="stock-editor",
        actions=(rbac.Action.VIEW_INVENTORY, rbac.Action.EDIT_INVENTORY),
    )
    assert rbac.can(editor, rbac.Action.EDIT_INVENTORY, space.pk)
    assert not rbac.can(editor, rbac.Action.MANAGE_QR, space.pk)
    product = unit_product(space, count=2)
    before = state(product)

    refused = generate_units(editor, product, 2, add_units=True)

    assert refused.status_code in (403, 404), refused.data
    assert state(product) == before
    assert not AuditLog.objects.filter(action="asset_units.generated").exists()


def test_convert_to_units_is_refused_through_each_open_handover_and_allowed_after_return():
    space = make_space("conv-handover")
    manager = make_member("conv-handover-sm", space)
    product = quantity_product(space, total=4)
    request, item = pending_request(space, product, 2)

    assert accept(manager, request, item, 2).status_code == 200
    for attempt in ("reserved", "issued"):
        before = state(product)
        refused = convert_to_units(manager, product)
        assert refused.status_code == 409, (attempt, refused.data)
        assert refused.data["code"] == "tracking_mode_locked"
        assert patch_product(manager, product, {"tracking_mode": TrackingMode.INDIVIDUAL}).status_code == 409
        assert state(product) == before
        assert not units(product)
        assert_invariant(product)
        if attempt == "reserved":
            assert issue(manager, request).status_code == 200
            _expect(product, available=2, reserved=0, issued=2)

    returned = return_request(manager, request, [{"item_id": item.pk, "returned": 2, "damaged": 0, "missing": 0}])
    assert returned.status_code == 200, returned.data
    assert convert_to_units(manager, product).status_code == 200
    _expect(product, total=4, available=4)


def test_convert_to_units_is_refused_while_a_unit_is_lent_by_direct_handout():
    space = make_space("conv-lent")
    manager = make_member("conv-lent-sm", space)
    product = quantity_product(space, total=3)
    lent = direct_loan(manager, space, items=[{"product_id": product.pk, "quantity": 1}])
    assert lent.status_code == 201, lent.data
    before = state(product)

    assert convert_to_units(manager, product).status_code == 409
    assert state(product) == before

    loan = PublicToolLoan.objects.get()
    item = loan.request.items.get()
    assert direct_return(manager, loan, [{"item_id": item.pk, "returned": 1}]).status_code == 200
    assert convert_to_units(manager, product).status_code == 200
    _expect(product, total=3, available=3)


def test_fix_shelf_stock_converts_into_maintenance_units_and_is_then_repaired_per_unit():
    space = make_space("conv-shelf")
    manager = make_member("conv-shelf-sm", space)
    product = quantity_product(space, total=4)
    assert shelf(manager, product, "shelve", 2).status_code == 200

    # The app converts the shelf rather than refusing: each shelved unit becomes MAINTENANCE.
    assert convert_to_units(manager, product).status_code == 200
    _expect(product, total=4, available=2, needs_fix=2)
    assert len(units(product, A.MAINTENANCE)) == 2

    before = state(product)
    assert shelf(manager, product, "repair", 1).status_code == 400  # aggregate action is quantity-only
    assert state(product) == before

    assert unit_fix(manager, units(product, A.MAINTENANCE)[0], "repair").status_code == 200
    _expect(product, total=4, available=3, needs_fix=1)


def test_convert_to_quantity_is_refused_while_units_are_reserved_issued_or_lent():
    space = make_space("conv-units-busy")
    manager = make_member("conv-units-busy-sm", space)
    product = unit_product(space, count=3)
    request, item = pending_request(space, product, 1)
    assert accept(manager, request, item, 1).status_code == 200
    _expect(product, available=2, reserved=1)

    def refused(step):
        before = state(product)
        response = convert_to_quantity(manager, product)
        assert response.status_code == 409, (step, response.data)
        assert state(product) == before
        assert_invariant(product)

    refused("reserved by an accepted request")
    out = units(product, A.AVAILABLE)[0]
    assert issue(manager, request, [unit_qr(out).payload]).status_code == 200
    refused("issued on the request")
    lend = units(product, A.AVAILABLE)[0]
    assert direct_loan(manager, space, qr_payloads=[unit_qr(lend).payload]).status_code == 201
    _expect(product, available=1, issued=2)
    refused("lent by direct handout")

    returned = return_request(manager, request, [{"item_id": item.pk, "returned": 1, "damaged": 0, "missing": 0,
                                                   "assets": [{"asset_id": out.pk, "outcome": "returned"}]}])
    assert returned.status_code == 200, returned.data
    loan = PublicToolLoan.objects.get()
    loan_item = loan.request.items.get()
    back = direct_return(manager, loan, [{"item_id": loan_item.pk, "returned": 1,
                                          "assets": [{"asset_id": lend.pk, "outcome": "returned"}]}],
                         qr_payload=unit_qr(lend).payload)
    assert back.status_code == 200, back.data
    _expect(product, total=3, available=3, issued=0)

    assert convert_to_quantity(manager, product).status_code == 200
    assert counts(product)["total_quantity"] == 3
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.QUANTITY
    _expect(product, total=3, available=3)

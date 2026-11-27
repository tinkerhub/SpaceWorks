"""Every way staff edit an inventory item, crossed with every role.

Super Admin, Space Manager and Inventory Manager may make each edit; Machine Manager,
Member, a handover-only custom role, a restricted or suspended manager and a manager of
another makerspace are refused (403/404) and the item, its units, its adjustment ledger
and its audit trail are left exactly as they were.
"""

import pytest

from apps.audit.models import AuditLog
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.operations.models import InventoryAdjustment
from tests.inventory_edit_flows.helpers import (
    ALLOWED_EDITORS,
    API,
    REFUSED_EDITORS,
    adjust,
    assert_invariant,
    convert_to_quantity,
    convert_to_units,
    generate_units,
    make_role_user,
    patch_product,
    quantity_product,
    retire_unit,
    set_available,
    shelf,
    state,
    unit_fix,
    unit_product,
    units,
)
from tests.return_helpers import authenticated_client, make_space

pytestmark = pytest.mark.django_db


def _quantity(space):
    return quantity_product(space, total=5), None


def _archived(space):
    return quantity_product(space, total=5, is_archived=True), None


def _individual(space):
    product = unit_product(space, count=2)
    return product, units(product)[0]


# name -> (setup, call(user, product, unit), expected status, audit action, check(product, unit))
OPERATIONS = {
    "edit_details": (
        _quantity,
        lambda user, product, unit: patch_product(user, product, {"name": "Renamed PSU", "storage_location": "Shelf 9"}),
        200, "inventory.updated",
        lambda product, unit: product.name == "Renamed PSU" and product.storage_location == "Shelf 9",
    ),
    "adjust_quantity": (
        _quantity,
        lambda user, product, unit: adjust(user, product, delta_available=2, reason="Found two more"),
        200, "inventory.quantity_adjusted",
        lambda product, unit: (product.total_quantity, product.available_quantity) == (7, 7),
    ),
    "set_available": (
        _quantity,
        lambda user, product, unit: set_available(user, product, 3),
        200, "inventory.quantity_adjusted",
        lambda product, unit: (product.total_quantity, product.available_quantity) == (3, 3),
    ),
    "archive": (
        _quantity,
        lambda user, product, unit: patch_product(user, product, {"is_archived": True}),
        200, "inventory.updated",
        lambda product, unit: product.is_archived,
    ),
    "unarchive": (
        _archived,
        lambda user, product, unit: patch_product(user, product, {"is_archived": False}),
        200, "inventory.updated",
        lambda product, unit: not product.is_archived,
    ),
    "quantity_to_fix_shelf": (
        _quantity,
        lambda user, product, unit: shelf(user, product, "shelve", 1),
        200, "inventory.needs_fix_shelve",
        lambda product, unit: (product.available_quantity, product.needs_fix_quantity) == (4, 1),
    ),
    "convert_to_units": (
        _quantity,
        lambda user, product, unit: convert_to_units(user, product),
        200, "inventory.converted_to_units",
        lambda product, unit: product.tracking_mode == TrackingMode.INDIVIDUAL and len(units(product)) == 5,
    ),
    "convert_to_quantity": (
        _individual,
        lambda user, product, unit: convert_to_quantity(user, product),
        200, "inventory.converted_to_quantity",
        lambda product, unit: product.tracking_mode == TrackingMode.QUANTITY and product.total_quantity == 2,
    ),
    "add_unit": (
        _individual,
        lambda user, product, unit: generate_units(user, product, 1),
        201, "asset_units.generated",
        lambda product, unit: product.total_quantity == 3 and len(units(product)) == 3,
    ),
    "retire_unit": (
        _individual,
        lambda user, product, unit: retire_unit(user, unit),
        200, "asset.retired",
        lambda product, unit: product.total_quantity == 1
        and InventoryAsset.objects.get(pk=unit.pk).status == InventoryAsset.Status.RETIRED,
    ),
    "unit_to_fix_shelf": (
        _individual,
        lambda user, product, unit: unit_fix(user, unit, "shelve"),
        200, "inventory.asset_needs_fix_shelve",
        lambda product, unit: product.needs_fix_quantity == 1
        and InventoryAsset.objects.get(pk=unit.pk).status == InventoryAsset.Status.MAINTENANCE,
    ),
    "edit_unit_details": (
        _individual,
        lambda user, product, unit: authenticated_client(user).patch(
            f"{API}/assets/{unit.pk}", {"notes": "Chuck replaced", "serial_number": "SN-1"}, format="json",
        ),
        200, "inventory.asset_updated",
        lambda product, unit: InventoryAsset.objects.get(pk=unit.pk).notes == "Chuck replaced",
    ),
}
EDIT_AUDIT_ACTIONS = {spec[3] for spec in OPERATIONS.values()}


def _audit_count():
    return AuditLog.objects.filter(action__in=EDIT_AUDIT_ACTIONS).count()


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
@pytest.mark.parametrize("kind", ALLOWED_EDITORS)
def test_editor_roles_can_make_every_inventory_edit(kind, operation):
    setup, call, expected, audit_action, check = OPERATIONS[operation]
    space = make_space("matrix")
    user = make_role_user(kind, space)
    product, unit = setup(space)

    response = call(user, product, unit)

    assert response.status_code == expected, response.data
    product.refresh_from_db()
    assert check(product, unit), (operation, response.data)
    assert_invariant(product)
    assert AuditLog.objects.filter(action=audit_action, actor=user, makerspace=space).exists()


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
@pytest.mark.parametrize("kind", REFUSED_EDITORS)
def test_non_editor_roles_are_refused_every_inventory_edit_without_side_effects(kind, operation):
    setup, call, _expected, _audit_action, _check = OPERATIONS[operation]
    space = make_space("matrix")
    user = make_role_user(kind, space)
    product, unit = setup(space)
    before = state(product)
    audit_before = _audit_count()
    ledger_before = InventoryAdjustment.objects.filter(product=product).count()

    response = call(user, product, unit)

    if kind in ("restricted_manager", "suspended_manager"):
        assert response.status_code == 403, response.data
    elif kind == "other_space_manager":
        # Another tenant's item must not even be confirmed to exist.
        assert response.status_code == 404, response.data
    else:
        assert response.status_code in (403, 404), response.data
    assert state(product) == before
    assert _audit_count() == audit_before
    assert InventoryAdjustment.objects.filter(product=product).count() == ledger_before
    assert_invariant(product)


@pytest.mark.parametrize("kind", REFUSED_EDITORS)
def test_non_editor_roles_cannot_create_inventory(kind):
    space = make_space("matrix")
    user = make_role_user(kind, space)

    response = authenticated_client(user).post(
        f"{API}/makerspace/{space.pk}/inventory", {"name": "Sneaky item", "total_quantity": 3}, format="json",
    )

    assert response.status_code in (403, 404), response.data
    assert not InventoryProduct.objects.filter(name="Sneaky item").exists()
    assert not AuditLog.objects.filter(action="inventory.created").exists()


@pytest.mark.parametrize("kind", ALLOWED_EDITORS)
def test_editor_roles_create_a_quantity_item_with_every_unit_available(kind):
    space = make_space("matrix")
    user = make_role_user(kind, space)

    response = authenticated_client(user).post(
        f"{API}/makerspace/{space.pk}/inventory", {"name": "Fresh item", "total_quantity": 3}, format="json",
    )

    assert response.status_code == 201, response.data
    product = InventoryProduct.objects.get(pk=response.data["id"])
    assert assert_invariant(product)["available_quantity"] == 3
    assert AuditLog.objects.filter(action="inventory.created", actor=user, target_id=str(product.pk)).exists()

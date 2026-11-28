"""New quantity items start fully available; individual tracking needs the asset_units module."""
import pytest

from apps.inventory.models import InventoryProduct, TrackingMode
from apps.makerspaces.models import Makerspace
from apps.makerspaces.module_registry import core_module_keys
from tests.return_helpers import authenticated_client, make_member, make_product, make_space

pytestmark = pytest.mark.django_db

CORE = frozenset(core_module_keys())


def create(user, space, data):
    return authenticated_client(user).post(
        f"/api/v1/admin/makerspace/{space.pk}/inventory", {"name": "Bench Supply", **data}, format="json"
    )


def patch(user, product, data):
    return authenticated_client(user).patch(f"/api/v1/admin/inventory/{product.pk}", data, format="json")


def space_with(slug, modules):
    return Makerspace.objects.create(name=slug, slug=slug, enabled_modules=sorted(modules))


def test_create_refuses_total_above_available():
    space = make_space("create-mismatch")
    manager = make_member("create-mismatch-sm", space)

    response = create(manager, space, {"total_quantity": 10, "available_quantity": 7})

    assert response.status_code == 400
    assert "available_quantity" in response.data
    assert not InventoryProduct.objects.filter(makerspace=space).exists()


@pytest.mark.parametrize("sent", ["total_quantity", "available_quantity"])
def test_create_with_one_count_sets_both(sent):
    space = make_space(f"create-one-{sent[:5]}")
    manager = make_member(f"create-one-{sent[:5]}-sm", space)

    response = create(manager, space, {sent: 5})

    assert response.status_code == 201, response.data
    product = InventoryProduct.objects.get(makerspace=space)
    assert (product.total_quantity, product.available_quantity) == (5, 5)


def test_individual_tracking_is_refused_while_asset_units_is_off():
    space = space_with("mode-off", CORE)
    manager = make_member("mode-off-sm", space)
    product = make_product(space, total_quantity=0, available_quantity=0)

    switched = patch(manager, product, {"tracking_mode": TrackingMode.INDIVIDUAL})
    created = create(manager, space, {"tracking_mode": TrackingMode.INDIVIDUAL})

    assert switched.status_code == 400 and "Asset units" in str(switched.data["tracking_mode"])
    assert created.status_code == 400 and "Asset units" in str(created.data["tracking_mode"])
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.QUANTITY
    assert InventoryProduct.objects.filter(makerspace=space).count() == 1


def test_individual_switch_still_works_with_asset_units_on():
    space = make_space("mode-on")
    manager = make_member("mode-on-sm", space)
    product = make_product(space, total_quantity=0, available_quantity=0)

    assert patch(manager, product, {"tracking_mode": TrackingMode.INDIVIDUAL}).status_code == 200
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.INDIVIDUAL


def test_unchanged_individual_mode_in_a_patch_is_not_a_switch():
    space = space_with("mode-noop", CORE)
    manager = make_member("mode-noop-sm", space)
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=0, available_quantity=0)

    response = patch(manager, product, {"tracking_mode": TrackingMode.INDIVIDUAL, "name": "Renamed"})

    assert response.status_code == 200, response.data
    product.refresh_from_db()
    assert product.name == "Renamed"


def test_product_patch_follows_the_staff_admin_module():
    space = make_space("patch-staff-off")
    manager = make_member("patch-staff-off-sm", space)
    product = make_product(space, name="Original")
    # Core modules are re-added on save, so drop it with a raw UPDATE (a legacy row).
    Makerspace.objects.filter(pk=space.pk).update(
        enabled_modules=[key for key in space.enabled_modules if key != "staff_admin"]
    )

    response = patch(manager, product, {"name": "Changed"})

    assert response.status_code == 400 and "staff_admin" in str(response.data["module"])
    product.refresh_from_db()
    assert product.name == "Original"

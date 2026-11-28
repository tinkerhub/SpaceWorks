"""Quota checks at every product/asset creation point, and /control/ quantity edits held
to the staff API's bounds.

Managed limits are dormant on a self-host (`limits.is_self_host()`), so every new check is
exercised both ways: refused on a managed platform at the cap, a no-op on a self-host.
"""

import pytest
from django.contrib import admin
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.forms.models import model_to_dict
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.boxes.models import QrCode
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.makerspaces import limits
from apps.operations.models import StockTransfer
from tests.inventory_edit_flows.helpers import (
    API,
    assert_invariant,
    make_superadmin,
    patch_product,
    quantity_product,
    state,
    unit_product,
    unit_qr,
    units,
)
from tests.return_helpers import authenticated_client, make_box, make_member, make_space, make_user

pytestmark = pytest.mark.django_db



@pytest.fixture
def managed(monkeypatch):
    """A managed platform for the quota module only (limits are dormant on self-hosts)."""
    monkeypatch.setattr(limits, "is_self_host", lambda: False)


def _cap(space, **limits):
    space.resource_limit_overrides = limits
    space.save(update_fields=["resource_limit_overrides"])


def _transfer(user, space, **body):
    return authenticated_client(user).post(
        f"{API}/makerspace/{space.pk}/stock-transfers", {"reason": "Rebalance", **body}, format="json",
    )


# --- 5. transfer split rows -------------------------------------------------------

def test_a_transfer_split_row_is_refused_at_the_product_cap_and_moves_nothing(managed):
    space = make_space("quota-split")
    manager = make_member("quota-split-sm", space)
    shelf_a, shelf_b = make_box(space, "Shelf A"), make_box(space, "Shelf B")
    product = quantity_product(space, total=5, box=shelf_a)
    _cap(space, products=1)
    before = state(product)

    response = _transfer(manager, space, source_container_id=shelf_a.pk, destination_container_id=shelf_b.pk,
                         lines=[{"product_id": product.pk, "quantity": 2}])

    assert response.status_code == 400, response.data
    assert "limit" in response.data
    assert state(product) == before
    assert not StockTransfer.objects.exists()
    assert InventoryProduct.objects.filter(makerspace=space).count() == 1


def test_a_transfer_split_row_is_unlimited_on_a_self_host():
    space = make_space("quota-split-self")
    manager = make_member("quota-split-self-sm", space)
    shelf_a, shelf_b = make_box(space, "Shelf A"), make_box(space, "Shelf B")
    product = quantity_product(space, total=5, box=shelf_a)
    _cap(space, products=1)  # stored overrides are ignored on a self-host

    response = _transfer(manager, space, source_container_id=shelf_a.pk, destination_container_id=shelf_b.pk,
                         lines=[{"product_id": product.pk, "quantity": 2}])

    assert response.status_code == 201, response.data
    assert assert_invariant(product)["total_quantity"] == 3
    assert assert_invariant(InventoryProduct.objects.get(makerspace=space, box=shelf_b))["total_quantity"] == 2


# --- 5. cross-makerspace destination products --------------------------------------

def test_a_cross_makerspace_destination_product_counts_against_the_destination_cap(managed):
    source_space, destination_space = make_space("quota-xfer-src"), make_space("quota-xfer-dst")
    admin_user = make_superadmin("quota-xfer-sa")
    product = quantity_product(source_space, name="Hot glue gun", total=5)
    _cap(destination_space, products=0)
    before = state(product)

    refused = _transfer(admin_user, source_space, destination_makerspace_id=destination_space.pk,
                        lines=[{"product_id": product.pk, "quantity": 2}])

    assert refused.status_code == 400, refused.data
    assert "limit" in refused.data
    assert state(product) == before
    assert not InventoryProduct.objects.filter(makerspace=destination_space).exists()

    _cap(destination_space, products=1)
    moved = _transfer(admin_user, source_space, destination_makerspace_id=destination_space.pk,
                      lines=[{"product_id": product.pk, "quantity": 2}])
    assert moved.status_code == 201, moved.data
    assert assert_invariant(InventoryProduct.objects.get(makerspace=destination_space))["total_quantity"] == 2


# --- 5. asset rebind destinations --------------------------------------------------

def _move_unit(actor, space_from, space_to):
    product = unit_product(space_from, count=1, name="Travel drill")
    asset = units(product)[0]
    qr = unit_qr(asset)
    response = authenticated_client(actor).post(
        f"{API}/qr/{qr.pk}/rebind-target",
        {"target_type": QrCode.TargetType.ASSET, "target_id": asset.pk,
         "destination_makerspace_id": space_to.pk, "new_name": ""},
        format="json",
    )
    return response, product, asset


@pytest.mark.parametrize("cap", [{"assets": 0}, {"products": 0}])
def test_an_asset_moved_across_makerspaces_counts_against_the_destination_caps(managed, cap):
    source_space, destination_space = make_space("quota-move-src"), make_space("quota-move-dst")
    _cap(destination_space, **cap)
    actor = make_superadmin("quota-move-sa")

    response, product, asset = _move_unit(actor, source_space, destination_space)

    assert response.status_code == 400, response.data
    asset.refresh_from_db()
    assert (asset.makerspace_id, asset.product_id) == (source_space.pk, product.pk)
    assert not InventoryProduct.objects.filter(makerspace=destination_space).exists()
    assert_invariant(product)


def test_an_asset_move_is_unlimited_on_a_self_host():
    source_space, destination_space = make_space("quota-move-self-src"), make_space("quota-move-self-dst")
    _cap(destination_space, assets=0, products=0)
    actor = make_superadmin("quota-move-self-sa")

    response, product, asset = _move_unit(actor, source_space, destination_space)

    assert response.status_code == 200, response.data
    asset.refresh_from_db()
    assert asset.makerspace_id == destination_space.pk
    assert_invariant(asset.product)
    assert_invariant(product)


# --- 4. /control/ quantity adjustments and unarchive --------------------------------

def _control_superuser(username):
    return make_user(username, role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE,
                     is_staff=True, is_superuser=True)


def _control_adjust(product, **fields):
    client = Client()
    client.force_login(_control_superuser(f"control-adjust-{product.pk}-{len(fields)}"))
    data = {"action": "adjust_quantities", ACTION_CHECKBOX_NAME: [str(product.pk)], "index": "0",
            "apply": "1", "reason": "Shelf count", **fields}
    return client.post(reverse("admin:inventory_inventoryproduct_changelist"), data, follow=True)


@pytest.mark.parametrize("deltas", [
    {"delta_available": "0", "delta_damaged": "0", "delta_lost": "0"},
    {"delta_available": "2000000", "delta_damaged": "0", "delta_lost": "0"},
    {"delta_available": "0", "delta_damaged": "-1000001", "delta_lost": "0"},
])
def test_control_adjust_uses_the_api_bounds(deltas):
    product = quantity_product(make_space("control-adjust-bounds"), total=5)
    before, audits = state(product), AuditLog.objects.count()

    _control_adjust(product, **deltas)

    assert state(product) == before
    assert AuditLog.objects.count() == audits


def test_control_adjust_still_applies_a_valid_delta():
    product = quantity_product(make_space("control-adjust-ok"), total=5)

    _control_adjust(product, delta_available="-1", delta_damaged="1", delta_lost="0")

    current = assert_invariant(product)
    assert (current["available_quantity"], current["damaged_quantity"]) == (4, 1)


def _control_unarchive_form(product):
    model_admin = admin.site._registry[InventoryProduct]
    request = RequestFactory().get("/")
    request.user = _control_superuser(f"control-unarchive-{product.pk}")
    form_class = model_admin.get_form(request, product, change=True)
    assert "is_archived" in form_class.base_fields
    data = {key: value for key, value in model_to_dict(product).items() if key in form_class.base_fields}
    data["is_archived"] = False
    return form_class(data=data, instance=product)


def test_control_unarchive_is_held_to_the_quota(managed):
    space = make_space("control-unarchive-cap")
    manager = make_member("control-unarchive-cap-sm", space)
    stored = unit_product(space, count=2, name="Stored drill", with_qr=False)
    assert patch_product(manager, stored, {"is_archived": True}).status_code == 200
    unit_product(space, count=1, name="Shop drill", with_qr=False)
    _cap(space, assets=2)

    form = _control_unarchive_form(InventoryProduct.objects.get(pk=stored.pk))

    assert not form.is_valid()
    assert "is_archived" in form.errors
    assert "limit" in str(form.errors["is_archived"])
    assert InventoryProduct.objects.get(pk=stored.pk).is_archived is True


def test_control_unarchive_is_unlimited_on_a_self_host():
    space = make_space("control-unarchive-self")
    manager = make_member("control-unarchive-self-sm", space)
    stored = unit_product(space, count=2, name="Stored drill", with_qr=False)
    assert patch_product(manager, stored, {"is_archived": True}).status_code == 200
    _cap(space, assets=0, products=0)

    form = _control_unarchive_form(InventoryProduct.objects.get(pk=stored.pk))
    form.is_valid()

    assert "is_archived" not in form.errors
    assert InventoryAsset.objects.filter(product=stored).count() == 2

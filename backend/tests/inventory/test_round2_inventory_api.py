import pytest
from django.urls import reverse

from apps.admin_api import views_assets, views_inventory_conversion, views_inventory_products
from apps.audit.models import AuditLog
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from tests.return_helpers import authenticated_client, make_member, make_product, make_space

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("action", "available", "needs_fix", "after"),
    [
        ("shelve", 5, 3, (4, 4, 8)),
        ("repair", 5, 3, (6, 2, 8)),
        ("scrap", 5, 3, (5, 2, 7)),
    ],
)
def test_needs_fix_checks_both_counts_and_audits_only_the_first_move(
    action, available, needs_fix, after,
):
    space = make_space("round2-shelf")
    actor = make_member("round2-shelf-editor", space)
    product = make_product(space, total_quantity=8, available_quantity=available, needs_fix_quantity=needs_fix)
    url = reverse("admin-needs-fix-action", args=[product.pk])
    client = authenticated_client(actor)
    data = {
        "action": action, "quantity": 1,
        "expected_available": available, "expected_needs_fix": needs_fix,
    }

    for field in ("expected_available", "expected_needs_fix"):
        incomplete = client.post(url, {"action": action, "quantity": 1, field: data[field]}, format="json")
        assert incomplete.status_code == 400
        stale = client.post(url, {**data, field: data[field] - 1}, format="json")
        assert stale.status_code == 409
        assert stale.data["code"] == "stale_count"
    first = client.post(url, data, format="json")
    assert first.status_code == 200, first.data
    repeat = client.post(url, data, format="json")
    assert repeat.status_code == 409
    assert repeat.data["code"] == "stale_count"

    product.refresh_from_db()
    assert (product.available_quantity, product.needs_fix_quantity, product.total_quantity) == after
    event = AuditLog.objects.get(action=f"inventory.needs_fix_{action}", target_id=str(product.pk))
    assert event.actor_id == actor.pk and event.makerspace_id == space.pk
    assert event.meta["before"]["available_quantity"] == available
    assert event.meta["before"]["needs_fix_quantity"] == needs_fix
    assert event.meta["after"]["available_quantity"] == after[0]
    assert event.meta["after"]["needs_fix_quantity"] == after[1]
    assert event.meta["after"]["total_quantity"] == after[2]


@pytest.mark.parametrize(
    ("action", "after"), [("shelve", (4, 4, 8)), ("repair", (6, 2, 8)), ("scrap", (5, 2, 7))],
)
def test_needs_fix_accepts_legacy_payload_and_checks_stock(action, after):
    space = make_space("legacy-shelf")
    actor = make_member("legacy-shelf-editor", space)
    product = make_product(space, total_quantity=8, available_quantity=5, needs_fix_quantity=3)
    client = authenticated_client(actor)
    url = reverse("admin-needs-fix-action", args=[product.pk])

    first = client.post(url, {"action": action, "quantity": 1}, format="json")
    assert first.status_code == 200, first.data
    assert tuple(first.data[field] for field in ("available_quantity", "needs_fix_quantity", "total_quantity")) == after
    too_many = client.post(url, {"action": action, "quantity": 9}, format="json")
    assert too_many.status_code == 400, too_many.data
    assert AuditLog.objects.filter(action=f"inventory.needs_fix_{action}", target_id=str(product.pk)).count() == 1


@pytest.mark.parametrize(
    ("module", "route", "method", "payload"),
    [
        (views_assets, "admin-inventory-asset-detail", "patch", {"notes": "Source edit"}),
        (views_assets, "admin-inventory-asset-fix-status", "post", {"action": "repair"}),
        (views_inventory_conversion, "admin-inventory-asset-retire", "post", {}),
    ],
)
def test_asset_write_refuses_when_its_initially_admitted_binding_has_moved(
    monkeypatch, module, route, method, payload,
):
    source, destination = make_space("round2-move-source"), make_space("round2-move-dest")
    source.enabled_modules = sorted(set(source.enabled_modules) | {"staff_admin", "asset_units"})
    source.save(update_fields=["enabled_modules"])
    actor = make_member("round2-source-editor", source)
    original = make_product(source, tracking_mode=TrackingMode.INDIVIDUAL)
    target = make_product(destination, tracking_mode=TrackingMode.INDIVIDUAL)
    asset = InventoryAsset.objects.create(
        makerspace=source, product=original, asset_tag="SW-STALE",
        status=InventoryAsset.Status.MAINTENANCE,
    )
    # The held result of the first lookup predates a committed rebind. Everything
    # after that read goes through the real service and database tenant predicates.
    InventoryAsset.objects.filter(pk=asset.pk).update(makerspace=destination, product=target)
    monkeypatch.setattr(module, "get_object_or_404", lambda *args, **kwargs: asset)
    response = getattr(authenticated_client(actor), method)(
        reverse(route, args=[asset.pk]), payload, format="json",
    )
    assert response.status_code == 404
    asset.refresh_from_db()
    assert (asset.makerspace_id, asset.product_id, asset.status, asset.notes) == (
        destination.pk, target.pk, InventoryAsset.Status.MAINTENANCE, "",
    )
    assert not AuditLog.objects.filter(target_type="inventory.inventoryasset", target_id=str(asset.pk)).exists()


def test_asset_repair_writes_one_audit_with_status_and_reconciled_product_balance():
    space = make_space("round2-asset-reconcile")
    space.enabled_modules = sorted(set(space.enabled_modules) | {"staff_admin", "asset_units"})
    space.save(update_fields=["enabled_modules"])
    actor = make_member("round2-repair-editor", space)
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL)
    asset = InventoryAsset.objects.create(
        makerspace=space, product=product, asset_tag="SW-REPAIR", status=InventoryAsset.Status.MAINTENANCE,
    )

    response = authenticated_client(actor).post(
        reverse("admin-inventory-asset-fix-status", args=[asset.pk]), {"action": "repair"}, format="json",
    )

    assert response.status_code == 200, response.data
    assert response.data["status"] == InventoryAsset.Status.AVAILABLE
    event = AuditLog.objects.get(action="inventory.asset_needs_fix_repair", target_id=str(asset.pk))
    assert event.actor_id == actor.pk and event.makerspace_id == space.pk
    assert event.meta["before"]["status"] == InventoryAsset.Status.MAINTENANCE
    assert event.meta["before"]["total_quantity"] == 10
    assert event.meta["after"]["status"] == InventoryAsset.Status.AVAILABLE
    assert event.meta["after"]["total_quantity"] == 1
    assert event.meta["after"]["available_quantity"] == 1


def test_create_and_archive_roll_back_if_the_audit_insert_fails(monkeypatch):
    space = make_space("round2-audit-rollback")
    actor = make_member("round2-audit-editor", space)
    client = authenticated_client(actor)
    product = make_product(space)

    def fail(*args, **kwargs):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(views_inventory_products.audit, "record", fail)
    with pytest.raises(RuntimeError, match="audit write failed"):
        client.post(f"/api/v1/admin/makerspace/{space.pk}/inventory", {"name": "New product"}, format="json")
    assert not InventoryProduct.objects.filter(makerspace=space, name="New product").exists()
    with pytest.raises(RuntimeError, match="audit write failed"):
        client.patch(reverse("admin-inventory-detail", args=[product.pk]), {"is_archived": True}, format="json")
    product.refresh_from_db()
    assert product.is_archived is False


def test_archive_audit_reads_the_current_reservation_under_lock(monkeypatch):
    space = make_space("round2-archive")
    actor = make_member("round2-archive-editor", space)
    product = make_product(space)
    require_locked = views_inventory_products.require_module_locked

    def intervening_reservation(*args, **kwargs):
        maker = require_locked(*args, **kwargs)
        InventoryProduct.objects.filter(pk=product.pk).update(available_quantity=8, reserved_quantity=2)
        return maker

    monkeypatch.setattr(views_inventory_products, "require_module_locked", intervening_reservation)
    response = authenticated_client(actor).patch(
        reverse("admin-inventory-detail", args=[product.pk]), {"is_archived": True}, format="json",
    )
    assert response.status_code == 200, response.data
    event = AuditLog.objects.get(action="inventory.updated", target_id=str(product.pk))
    assert event.meta["before"]["is_archived"] is False
    assert event.meta["after"]["is_archived"] is True
    assert event.meta["before"]["reserved_quantity"] == event.meta["after"]["reserved_quantity"] == 2
    assert event.meta["before"]["available_quantity"] == event.meta["after"]["available_quantity"] == 8

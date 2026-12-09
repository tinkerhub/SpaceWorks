"""Stocked items convert between quantity and unit tracking without changing counts."""
import pytest
from django.db import transaction

from apps.accounts import rbac
from apps.accounts.models import User
from apps.admin_api import views_inventory_conversion
from apps.audit.models import AuditLog
from apps.boxes.models import QrCode
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, TrackingMode
from apps.makerspaces.models import Makerspace, MakerspaceRole
from apps.makerspaces.module_registry import core_module_keys
from tests.handout_roles import make_handout_member
from tests.return_helpers import authenticated_client, make_box, make_member, make_product, make_space, make_user

pytestmark = pytest.mark.django_db

COUNTS = ("total_quantity", "available_quantity", "reserved_quantity", "issued_quantity",
          "damaged_quantity", "lost_quantity", "needs_fix_quantity")


def counts(product):
    product.refresh_from_db()
    return {field: getattr(product, field) for field in COUNTS}


def to_units(user, product):
    return authenticated_client(user).post(f"/api/v1/admin/inventory/{product.pk}/convert-to-units")


def to_quantity(user, product):
    return authenticated_client(user).post(f"/api/v1/admin/inventory/{product.pk}/convert-to-quantity")


def unit_product(manager, space, count, name="Scope"):
    product = make_product(space, name=name, total_quantity=0, available_quantity=0)
    response = authenticated_client(manager).post(
        f"/api/v1/admin/products/{product.pk}/assets/generate", {"count": count}, format="json"
    )
    assert response.status_code == 201, response.data
    product.refresh_from_db()
    return product


def move(asset, status):
    with transaction.atomic():
        availability.move_asset_status(InventoryAsset.objects.select_for_update().get(pk=asset.pk), status)


def statuses(product):
    return sorted(InventoryAsset.objects.filter(product=product).values_list("status", flat=True))


def open_request(space, product, status=HardwareRequest.Status.ACCEPTED):
    requester = make_user(f"req-{space.slug}")
    request = HardwareRequest.objects.create(
        makerspace=space, requester=requester, requester_username=requester.username, status=status,
    )
    HardwareRequestItem.objects.create(
        request=request, product=product, requested_quantity=1, accepted_quantity=1,
    )


def test_convert_to_units_creates_one_unit_per_counted_unit_and_keeps_counts():
    space = make_space("conv-units")
    manager = make_member("conv-units-sm", space)
    box = make_box(space)
    product = make_product(space, box=box, total_quantity=6, available_quantity=3,
                           damaged_quantity=1, lost_quantity=1, needs_fix_quantity=1)
    before = counts(product)

    response = to_units(manager, product)

    assert response.status_code == 200, response.data
    assert response.data["tracking_mode"] == TrackingMode.INDIVIDUAL
    assert counts(product) == before
    assert statuses(product) == sorted(["available"] * 3 + ["damaged", "lost", "maintenance"])
    assets = InventoryAsset.objects.filter(product=product)
    assert {asset.box_id for asset in assets} == {box.pk}
    assert sorted(a.asset_tag for a in assets) == [f"{product.pk}-{n:04d}" for n in range(1, 7)]
    # Units are created unlabelled; QR Tools' "generate missing" labels them later.
    assert not QrCode.objects.filter(target_type=QrCode.TargetType.ASSET, target_id__in=assets.values("pk")).exists()
    log = AuditLog.objects.get(action="inventory.converted_to_units", target_id=str(product.pk))
    assert log.meta["units_created"] == 6


def test_generate_missing_labels_every_converted_unit_without_adding_stock():
    space = make_space("conv-label")
    manager = make_member("conv-label-sm", space)
    product = make_product(space, total_quantity=3, available_quantity=3)
    assert to_units(manager, product).status_code == 200

    response = authenticated_client(manager).post(
        f"/api/v1/admin/products/{product.pk}/assets/generate", {"count": 3}, format="json"
    )

    assert response.status_code == 201, response.data
    assert counts(product)["total_quantity"] == 3
    assert QrCode.objects.filter(target_type=QrCode.TargetType.ASSET, status=QrCode.Status.ACTIVE,
                                 target_id__in=InventoryAsset.objects.filter(product=product).values("pk")).count() == 3


@pytest.mark.parametrize("held", [{"issued_quantity": 2}, {"reserved_quantity": 2}])
def test_convert_to_units_refuses_reserved_or_issued_stock(held):
    space = make_space("conv-held")
    manager = make_member("conv-held-sm", space)
    product = make_product(space, total_quantity=10, available_quantity=8, **held)
    before = counts(product)

    response = to_units(manager, product)

    assert response.status_code == 409
    assert response.data["code"] == "tracking_mode_locked"
    assert "2 unit(s)" in response.data["detail"] and "returned" in response.data["detail"]
    assert counts(product) == before
    assert not InventoryAsset.objects.filter(product=product).exists()


def test_convert_to_units_refuses_an_item_on_an_open_request():
    space = make_space("conv-open")
    manager = make_member("conv-open-sm", space)
    product = make_product(space, total_quantity=2, available_quantity=2)
    open_request(space, product)

    response = to_units(manager, product)

    assert response.status_code == 409
    assert "request" in response.data["detail"]
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.QUANTITY


def test_convert_needs_edit_inventory_and_the_asset_units_module():
    space = make_space("conv-perm")
    viewer = make_handout_member("conv-perm-view", space, slug="viewer", actions=(rbac.Action.VIEW_INVENTORY,))
    product = make_product(space, total_quantity=2, available_quantity=2)
    assert to_units(viewer, product).status_code == 403

    off = Makerspace.objects.create(name="conv-off", slug="conv-off", enabled_modules=sorted(core_module_keys()))
    manager = make_member("conv-off-sm", off)
    off_product = make_product(off, total_quantity=2, available_quantity=2)
    response = to_units(manager, off_product)
    assert response.status_code == 400 and "asset_units" in str(response.data)
    for item in (product, off_product):
        item.refresh_from_db()
        assert item.tracking_mode == TrackingMode.QUANTITY
        assert not InventoryAsset.objects.filter(product=item).exists()


@pytest.mark.parametrize("operation", ["convert-to-units", "convert-to-quantity", "retire"])
@pytest.mark.parametrize(("change", "status"), [
    ("edit_revoked", 403), ("scope_revoked", 404), ("actor_deactivated", 403), ("staff_disabled", 400),
])
def test_tracking_writes_recheck_authority_at_the_makerspace_lock(monkeypatch, operation, change, status):
    space = make_space("conv-recheck")
    manager = make_member("conv-recheck-sm", space)
    grants = (rbac.Action.VIEW_INVENTORY, rbac.Action.EDIT_INVENTORY)
    editor = make_handout_member("conv-recheck-editor", space, slug="editor", actions=grants)
    role_id = editor.makerspace_memberships.get(makerspace=space).assigned_role_id
    product = (
        make_product(space, total_quantity=2, available_quantity=2)
        if operation == "convert-to-units" else unit_product(manager, space, 2)
    )
    initial_mode = product.tracking_mode
    initial_counts = counts(product)
    initial_assets = statuses(product)
    qrs = QrCode.objects.filter(makerspace=space, target_type=QrCode.TargetType.ASSET).order_by("pk")
    initial_qrs = list(qrs.values_list("pk", "status", "revoked_at"))
    if operation == "retire":
        asset_id = InventoryAsset.objects.filter(product=product).values_list("pk", flat=True).first()
        path = f"/api/v1/admin/assets/{asset_id}/retire"
    else:
        path = f"/api/v1/admin/inventory/{product.pk}/{operation}"

    lock = views_inventory_conversion.require_module_locked

    def commit_intervening_change(*args, **kwargs):
        if change == "staff_disabled":
            Makerspace.objects.filter(pk=space.pk).update(
                enabled_modules=[key for key in space.enabled_modules if key != "staff_admin"],
            )
        elif change == "actor_deactivated":
            User.objects.filter(pk=editor.pk).update(is_active=False)
        else:
            grants = [rbac.Action.VIEW_INVENTORY] if change == "edit_revoked" else []
            MakerspaceRole.objects.filter(pk=role_id).update(granted_actions=grants)
        return lock(*args, **kwargs)

    monkeypatch.setattr(views_inventory_conversion, "require_module_locked", commit_intervening_change)
    response = authenticated_client(editor).post(path)

    assert response.status_code == status, response.data
    assert counts(product) == initial_counts and product.tracking_mode == initial_mode
    assert statuses(product) == initial_assets
    assert list(qrs.values_list("pk", "status", "revoked_at")) == initial_qrs
    assert not AuditLog.objects.filter(actor=editor, makerspace=space).exists()


def test_convert_to_units_skips_tags_already_taken_in_the_makerspace():
    space = make_space("conv-tags")
    manager = make_member("conv-tags-sm", space)
    product = make_product(space, total_quantity=2, available_quantity=2)
    other = make_product(space, name="Other", tracking_mode=TrackingMode.INDIVIDUAL,
                         total_quantity=0, available_quantity=0)
    InventoryAsset.objects.create(makerspace=space, product=other, asset_tag=f"{product.pk}-0002",
                                  status=InventoryAsset.Status.LOST)

    assert to_units(manager, product).status_code == 200

    tags = sorted(InventoryAsset.objects.filter(product=product).values_list("asset_tag", flat=True))
    assert tags == [f"{product.pk}-0003", f"{product.pk}-0004"]


def test_convert_to_quantity_keeps_counts_retires_units_and_revokes_qrs():
    space = make_space("conv-qty")
    manager = make_member("conv-qty-sm", space)
    product = unit_product(manager, space, 4)
    assets = list(InventoryAsset.objects.filter(product=product).order_by("pk"))
    move(assets[0], InventoryAsset.Status.DAMAGED)
    move(assets[1], InventoryAsset.Status.MAINTENANCE)
    before = counts(product)

    response = to_quantity(manager, product)

    assert response.status_code == 200, response.data
    assert response.data["tracking_mode"] == TrackingMode.QUANTITY
    assert counts(product) == before == {**before, "total_quantity": 4, "available_quantity": 2,
                                         "damaged_quantity": 1, "needs_fix_quantity": 1}
    assert set(statuses(product)) == {InventoryAsset.Status.RETIRED}
    qrs = QrCode.objects.filter(target_type=QrCode.TargetType.ASSET, target_id__in=[a.pk for a in assets])
    assert qrs.count() == 4 and set(qrs.values_list("status", flat=True)) == {QrCode.Status.REVOKED}
    assert AuditLog.objects.filter(action="inventory.converted_to_quantity", target_id=str(product.pk)).exists()


def test_convert_to_quantity_refuses_while_a_unit_is_issued():
    space = make_space("conv-qty-busy")
    manager = make_member("conv-qty-busy-sm", space)
    product = unit_product(manager, space, 2)
    issued = InventoryAsset.objects.filter(product=product).order_by("pk").first()
    move(issued, InventoryAsset.Status.ISSUED)
    before = counts(product)

    response = to_quantity(manager, product)

    assert response.status_code == 409
    assert issued.asset_tag in response.data["detail"]
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.INDIVIDUAL and counts(product) == before
    assert not QrCode.objects.filter(target_type=QrCode.TargetType.ASSET, status=QrCode.Status.REVOKED).exists()


def test_round_trip_and_plain_patch_points_at_the_convert_actions():
    space = make_space("conv-round")
    manager = make_member("conv-round-sm", space)
    product = make_product(space, total_quantity=2, available_quantity=2)

    patched = authenticated_client(manager).patch(
        f"/api/v1/admin/inventory/{product.pk}", {"tracking_mode": "individual"}, format="json"
    )
    assert patched.status_code == 409
    assert "Convert to individual units" in patched.data["detail"]

    assert to_units(manager, product).status_code == 200
    assert to_quantity(manager, product).status_code == 200
    log = authenticated_client(manager).get(
        "/api/v1/admin/audit-logs",
        {"makerspace": space.pk, "target_type": "inventory.inventoryproduct", "target_id": product.pk},
    )
    assert log.status_code == 200, log.data
    changes = [row for row in log.data["results"] if row["action"].startswith("inventory.converted_")]
    assert [(row["action"], row["actor"]) for row in changes] == [
        ("inventory.converted_to_quantity", manager.pk),
        ("inventory.converted_to_units", manager.pk),
    ]
    # Retired rows are history: they neither block a later conversion nor reuse a tag.
    assert to_units(manager, product).status_code == 200
    live = InventoryAsset.objects.filter(product=product).exclude(status=InventoryAsset.Status.RETIRED)
    assert sorted(live.values_list("asset_tag", flat=True)) == [f"{product.pk}-0003", f"{product.pk}-0004"]
    assert counts(product)["total_quantity"] == 2

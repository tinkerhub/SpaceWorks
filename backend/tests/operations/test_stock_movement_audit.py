from uuid import uuid4

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.boxes.models import QrCode
from apps.inventory.models import InventoryAsset, TrackingMode
from apps.operations.models import InventoryAdjustment, StocktakeLine, StocktakeSession, StockTransfer
from apps.operations import services
from tests.return_helpers import authenticated_client, make_box, make_member, make_product, make_space, make_user

pytestmark = pytest.mark.django_db


def test_stocktake_checks_exact_asset_status_and_box_then_audits_applied_lines():
    space = make_space("stocktake-fresh")
    actor = make_member("stocktake-fresh-manager", space)
    first_box, second_box = make_box(space), make_box(space)
    product = make_product(
        space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=1,
        available_quantity=0, damaged_quantity=1,
    )
    asset = InventoryAsset.objects.create(
        makerspace=space, product=product, asset_tag="A-1", status=InventoryAsset.Status.DAMAGED,
    )
    moved = make_product(space, name="Moved item", box=first_box)
    stayed = make_product(space, name="Counted item", box=first_box)
    stocktake = services.create_stocktake(actor, space, {})
    stale_asset = services.add_stocktake_line(actor, stocktake, {
        "asset_id": asset.pk, "condition": StocktakeLine.Condition.AVAILABLE, "counted_quantity": 1,
    })
    stale_product = services.add_stocktake_line(actor, stocktake, {
        "product_id": moved.pk, "counted_quantity": 8,
    })
    fresh = services.add_stocktake_line(actor, stocktake, {
        "product_id": stayed.pk, "counted_quantity": 8,
    })
    asset.status = InventoryAsset.Status.LOST
    asset.save(update_fields=["status"])
    moved.box = second_box
    moved.save(update_fields=["box"])

    services.complete_stocktake(actor, stocktake)
    services.approve_stocktake(actor, stocktake)
    applied = services.apply_stocktake_adjustments(actor, stocktake)

    assert {row["line_id"] for row in applied.skipped_lines} == {stale_asset.pk, stale_product.pk}
    asset.refresh_from_db()
    moved.refresh_from_db()
    stayed.refresh_from_db()
    assert asset.status == InventoryAsset.Status.LOST
    assert moved.available_quantity == 10
    assert stayed.available_quantity == 8
    assert AuditLog.objects.get(action="stocktake.approved").meta["completed_by_id"] == actor.pk
    event = AuditLog.objects.get(action="stocktake.adjustments_applied")
    assert event.meta["applied_lines"] == 1
    assert event.meta["lines"][0]["line_id"] == fresh.pk
    assert event.meta["lines"][0]["movements"][0]["delta"] == -2


def test_open_legacy_stocktake_applies_unscoped_and_off_bucket_lines():
    space = make_space("legacy-stocktake")
    actor = make_member("legacy-stocktake-manager", space)
    quantity_product = make_product(space)
    unit_product = make_product(
        space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=1,
        available_quantity=0, damaged_quantity=1,
    )
    asset = InventoryAsset.objects.create(
        makerspace=space, product=unit_product, asset_tag="LEGACY-1", status=InventoryAsset.Status.DAMAGED,
    )
    session = StocktakeSession.objects.create(makerspace=space, status=StocktakeSession.Status.APPROVED)
    StocktakeLine.objects.create(
        stocktake=session, product=quantity_product, expected_quantity=10,
        counted_quantity=8, variance_quantity=-2,
    )
    StocktakeLine.objects.create(
        stocktake=session, asset=asset, expected_quantity=0, counted_quantity=1, variance_quantity=1,
    )

    url = reverse("stocktake-apply-adjustments", args=[session.pk])
    response = authenticated_client(actor).post(url, {}, format="json")

    assert response.status_code == 200, response.data
    assert response.data["status"] == StocktakeSession.Status.APPLIED
    assert response.data["skipped_lines"] == []
    quantity_product.refresh_from_db()
    unit_product.refresh_from_db()
    asset.refresh_from_db()
    assert quantity_product.available_quantity == 8
    assert asset.status == InventoryAsset.Status.AVAILABLE
    assert (unit_product.available_quantity, unit_product.damaged_quantity) == (1, 0)


@pytest.mark.parametrize(("query", "expected_status"), [
    ("", StocktakeSession.Status.APPLIED),
    ("?result_version=2", StocktakeSession.Status.APPROVED),
])
def test_stocktake_all_skipped_keeps_the_requested_apply_contract(query, expected_status):
    space = make_space("stocktake-all-stale")
    actor = make_member("stocktake-all-stale-manager", space)
    product = make_product(space, box=make_box(space))
    session = services.create_stocktake(actor, space, {})
    line = services.add_stocktake_line(actor, session, {"product_id": product.pk, "counted_quantity": 8})
    services.complete_stocktake(actor, session)
    services.approve_stocktake(actor, session)
    product.box = None
    product.save(update_fields=["box"])

    url = reverse("stocktake-apply-adjustments", args=[session.pk]) + query
    response = authenticated_client(actor).post(url, {}, format="json")

    assert response.status_code == 200, response.data
    assert response.data["status"] == expected_status
    assert [skipped["line_id"] for skipped in response.data["skipped_lines"]] == [line.pk]
    session.refresh_from_db()
    assert session.status == expected_status
    assert not session.ledger_entries.exists()
    product.refresh_from_db()
    assert product.available_quantity == 10
    events = AuditLog.objects.filter(action="stocktake.adjustments_applied", target_id=str(session.pk))
    if expected_status == StocktakeSession.Status.APPLIED:
        assert events.get().meta["applied_lines"] == 0
    else:
        assert not events.exists()


def test_stocktake_counts_exact_asset_scanned_beyond_picker_page():
    space = make_space("stocktake-exact-scan")
    actor = make_member("stocktake-exact-scan-manager", space)
    box = make_box(space)
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=2, available_quantity=2)
    InventoryAsset.objects.create(makerspace=space, product=product, asset_tag="ASSET-001", box=box)
    target = InventoryAsset.objects.create(makerspace=space, product=product, asset_tag="ASSET-002", box=box)
    qr = QrCode.objects.create(
        makerspace=space, target_type=QrCode.TargetType.ASSET, target_id=target.pk,
        payload="stocktake-asset-002", created_by=actor,
    )
    session = services.create_stocktake(actor, space, {"container_id": box.pk})
    client = authenticated_client(actor)
    page = client.get(reverse("admin-inventory-assets", args=[product.pk]), {"page_size": 1})
    assert page.status_code == 200
    assert page.data["count"] == 2
    assert target.pk not in [asset["id"] for asset in page.data["results"]]

    scan = client.post(reverse("stocktake-resolve-scan", args=[session.pk]), {"payload": qr.payload}, format="json")
    assert scan.status_code == 200, scan.data
    assert (scan.data["asset_id"], scan.data["product_id"], scan.data["container_id"]) == (
        target.pk, product.pk, box.pk,
    )
    counted = client.post(
        reverse("stocktake-count-lines", args=[session.pk]),
        {"asset_id": scan.data["asset_id"], "container_id": scan.data["container_id"], "counted_quantity": 1},
        format="json",
    )
    assert counted.status_code == 201, counted.data
    assert counted.data["asset"] == target.pk


def test_transfer_replay_writes_one_pair_of_signed_adjustments_for_a_merge():
    space = make_space("transfer-replay")
    actor = make_member("transfer-replay-manager", space)
    source_box, destination_box = make_box(space), make_box(space)
    # Create destination first to include the opposite of source-first PK order.
    received = make_product(space, box=destination_box)
    source = make_product(space, box=source_box)
    client = authenticated_client(actor)
    url = reverse("stock-transfers", args=[space.pk])
    payload = {
        "source_container_id": source_box.pk, "destination_container_id": destination_box.pk,
        "reason": "Consolidate tools", "lines": [{"product_id": source.pk, "quantity": 3}],
        "idempotency_key": str(uuid4()),
    }

    first = client.post(url, payload, format="json")
    replay = client.post(url, payload, format="json")
    assert first.status_code == replay.status_code == 201
    assert first.data["id"] == replay.data["id"]
    assert set(InventoryAdjustment.objects.filter(transfer_id=first.data["id"]).values_list(
        "product_id", "delta_available",
    )) == {(source.pk, -3), (received.pk, 3)}
    event = AuditLog.objects.get(action="stock_transfer.applied")
    assert event.meta["lines"][0]["before"]["available_quantity"] == 10
    assert event.meta["lines"][0]["after"]["available_quantity"] == 7
    assert event.meta["lines"][0]["destination_stock"]["after"]["available_quantity"] == 13

    changed = {**payload, "lines": [{"product_id": source.pk, "quantity": 2}]}
    assert client.post(url, changed, format="json").status_code == 400
    assert StockTransfer.objects.count() == 1


def test_legacy_transfer_without_a_key_can_move_an_identical_second_delivery():
    space = make_space("legacy-transfer")
    actor = make_member("legacy-transfer-manager", space)
    source_box, destination_box = make_box(space), make_box(space)
    source = make_product(space, box=source_box)
    destination = make_product(space, box=destination_box)
    client = authenticated_client(actor)
    payload = {
        "source_container_id": source_box.pk, "destination_container_id": destination_box.pk,
        "reason": "Consolidate tools", "lines": [{"product_id": source.pk, "quantity": 3}],
    }
    url = reverse("stock-transfers", args=[space.pk])

    first = client.post(url, payload, format="json")
    second = client.post(url, payload, format="json")

    assert first.status_code == second.status_code == 201
    assert first.data["id"] != second.data["id"]
    source.refresh_from_db()
    destination.refresh_from_db()
    assert (source.available_quantity, destination.available_quantity) == (4, 16)


def test_cross_space_transfer_refuses_a_wrong_box_in_the_source_tenant():
    origin, destination = make_space("wrong-box-source"), make_space("wrong-box-dest")
    actor = make_user("wrong-box-admin", role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE)
    product = make_product(origin, box=make_box(origin))
    payload = {
        "source_container_id": make_box(origin).pk, "destination_makerspace_id": destination.pk,
        "reason": "Move tools", "lines": [{"product_id": product.pk, "quantity": 1}],
    }
    response = authenticated_client(actor).post(reverse("stock-transfers", args=[origin.pk]), payload, format="json")
    assert response.status_code == 400
    assert "product_id" in response.data
    assert not StockTransfer.objects.exists()


def test_transfer_rejects_multiple_units_on_an_asset_line():
    space = make_space("transfer-asset-count")
    actor = make_member("transfer-asset-manager", space)
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL)
    asset = InventoryAsset.objects.create(makerspace=space, product=product, asset_tag="asset-1")
    response = authenticated_client(actor).post(
        reverse("stock-transfers", args=[space.pk]),
        {"reason": "Relocate", "lines": [{"asset_id": asset.pk, "quantity": 2}]},
        format="json",
    )
    assert response.status_code == 400
    assert not StockTransfer.objects.exists()


def test_container_audit_records_qr_parent_and_activation_without_location_text():
    space = make_space("container-change-audit")
    actor = make_member("container-change-manager", space)
    parent = make_box(space)
    client = authenticated_client(actor)
    created = client.post(reverse("containers", args=[space.pk]), {"label": "Toolbox"}, format="json")
    assert created.status_code == 201, created.data
    box_id = created.data["id"]
    qr = QrCode.objects.get(makerspace=space, target_type=QrCode.TargetType.BOX, target_id=box_id)
    assert AuditLog.objects.get(action="container.created").meta["qr_code_id"] == qr.pk

    changed = client.post(
        reverse("container-move", args=[box_id]),
        {"parent_id": parent.pk, "location": "Private location text", "is_active": False}, format="json",
    )
    assert changed.status_code == 200, changed.data
    meta = AuditLog.objects.get(action="container.moved").meta
    assert meta["before"] == {"parent_id": None, "is_active": True}
    assert meta["after"] == {"parent_id": parent.pk, "is_active": False}
    assert meta["location_changed"] is True
    assert "Private location text" not in str(meta)

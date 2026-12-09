import csv
import io
from uuid import uuid4

import pytest
from django.apps import apps
from django.db.models.signals import post_migrate
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.inventory import availability
from apps.operations.models import InventoryAdjustment
from apps.procurement import services
from apps.procurement.models import ToBuyItem
from tests.return_helpers import authenticated_client, make_space
from tests.test_procurement_move_to_inventory import (
    make_inventory_manager,
    move_inventory_url,
    product,
    received_item,
)

pytestmark = pytest.mark.django_db


@pytest.mark.django_db(transaction=True)
def test_partial_receipts_replay_once_and_complete_only_at_order_balance():
    space = make_space("receipt-balance")
    actor = make_inventory_manager("receipt-actor", space)
    item = received_item(space, quantity=2)
    item.actual_unit_cost = "12.50"
    item.save(update_fields=["actual_unit_cost"])
    destination = product(space)
    client = authenticated_client(actor)
    url = move_inventory_url(item)
    first = {"mode": "topup", "product_id": destination.pk, "quantity": 1, "idempotency_key": str(uuid4())}
    response = client.post(url, first, format="json")
    assert response.status_code == 200, response.data
    assert response.data["inventory_received_quantity"] == 1
    assert response.data["inventory_outstanding_quantity"] == 1
    first_posted_at = response.data["moved_to_inventory_at"]
    assert first_posted_at is not None
    # The 1.0.0 service re-reads these fields under its row lock before posting.
    assert not ToBuyItem.objects.filter(
        pk=item.pk, kind=ToBuyItem.Kind.HARDWARE, status=ToBuyItem.Status.RECEIVED,
        moved_to_inventory_at__isnull=True,
    ).exists()
    assert client.post(url, first, format="json").status_code == 200
    unkeyed = {field: first[field] for field in ("mode", "product_id", "quantity")}
    assert client.post(url, unkeyed, format="json").status_code == 400
    assert client.post(url, {**first, "quantity": 2, "idempotency_key": str(uuid4())}, format="json").status_code == 400

    preview = client.get(reverse("analytics-generic", args=[space.pk, "procurement-performance"]))
    assert preview.status_code == 200, preview.data
    assert preview.data["typed_rows"][0]["received_units"] == 1
    assert preview.data["typed_rows"][0]["actual_total"] == "12.50"
    assert preview.data["typed_rows"][0]["inventoried_items"] == 0

    second = client.post(url, {**first, "idempotency_key": str(uuid4())}, format="json")
    assert second.status_code == 200, second.data
    assert second.data["inventory_received_quantity"] == 2
    assert second.data["inventory_outstanding_quantity"] == 0
    assert second.data["moved_to_inventory_at"] == first_posted_at
    detail_url = reverse("procurement:to-buy-detail", args=[item.pk])
    for amendment in ({"quantity": 3}, {"actual_unit_cost": "25.00"}):
        assert client.patch(detail_url, amendment, format="json").status_code == 400
    assert client.delete(detail_url).status_code == 400
    destination.refresh_from_db()
    assert destination.available_quantity == 4
    assert InventoryAdjustment.objects.filter(product=destination).count() == 2
    events = AuditLog.objects.filter(action="procurement.moved_to_inventory", target_id=str(item.pk))
    assert events.count() == 2
    assert {event.meta["after"]["outstanding_quantity"] for event in events} == {0, 1}

    # A legacy edit can change the displayed order quantity. It cannot reopen the receipt.
    ToBuyItem.objects.filter(pk=item.pk).update(quantity=20)
    assert client.get(detail_url).data["inventory_outstanding_quantity"] == 0
    assert client.post(url, {**first, "idempotency_key": str(uuid4())}, format="json").status_code == 400


def test_reupgrade_recovers_the_actual_amount_posted_by_legacy_images():
    space = make_space("receipt-reupgrade")
    actor = make_inventory_manager("receipt-reupgrade-manager", space)
    item = received_item(space, quantity=7)
    item.actual_unit_cost = "2.50"
    item.save(update_fields=["actual_unit_cost"])
    destination = product(space)
    posted_at = timezone.now()
    # The 1.0.0 service writes stock, the legacy marker, and an audit entry in one transaction.
    availability.adjust_quantities(
        destination, delta_available=3, delta_damaged=0, delta_lost=0,
        reason=f"Received from to-buy #{item.pk}", actor=actor,
    )
    ToBuyItem.objects.filter(pk=item.pk).update(
        moved_to_inventory_at=posted_at, resulting_product=destination, updated_at=posted_at,
    )
    audit.record(actor, "procurement.moved_to_inventory", makerspace=space, target=item, meta={
        "item_id": item.pk, "product_id": destination.pk, "quantity": 3, "mode": "topup",
    })

    client = authenticated_client(actor)
    detail_url = reverse("procurement:to-buy-detail", args=[item.pk])
    # Read paths also cover a final legacy write that commits after the re-upgrade backfill.
    detail = client.get(detail_url)
    assert detail.status_code == 200, detail.data
    assert detail.data["inventory_received_quantity"] == 3
    assert detail.data["inventory_outstanding_quantity"] == 0
    preview = client.get(reverse("analytics-generic", args=[space.pk, "procurement-performance"]))
    assert preview.status_code == 200, preview.data
    summary = preview.data["typed_rows"][0]
    assert summary["received_units"] == 3
    assert summary["actual_total"] == "7.50"
    assert summary["inventoried_items"] == 1

    item.refresh_from_db()
    assert item.inventory_received_quantity == 0
    config = apps.get_app_config("procurement")
    for _ in range(2):
        post_migrate.send(
            sender=config, app_config=config, using="default", apps=apps, plan=[],
            verbosity=0, interactive=False,
        )
    item.refresh_from_db()
    assert item.inventory_received_quantity == 3
    assert item.moved_to_inventory_at == posted_at
    response = client.post(move_inventory_url(item), {
        "mode": "topup", "product_id": destination.pk, "quantity": 4, "idempotency_key": str(uuid4()),
    }, format="json")
    assert response.status_code == 400
    destination.refresh_from_db()
    assert destination.available_quantity == 5
    assert InventoryAdjustment.objects.filter(product=destination).count() == 1


def test_move_rechecks_module_from_the_locked_item():
    space = make_space("receipt-module")
    actor = make_inventory_manager("receipt-manager", space)
    item = received_item(space)
    destination = product(space)
    space.enabled_modules.remove("procurement")
    space.save(update_fields=["enabled_modules"])

    with pytest.raises(ValidationError, match="procurement is disabled"):
        services.move_to_inventory(
            actor, item, mode="topup", product_id=destination.pk, quantity=1,
            is_public=False, public_availability_mode="hidden", show_public_count=False,
            public_self_checkout_enabled=False,
        )

    assert not InventoryAdjustment.objects.filter(product=destination).exists()


def test_procurement_report_preview_csv_and_xlsx_exclude_printing_for_inventory_manager():
    space = make_space("receipt-scope-report")
    actor = make_inventory_manager("receipt-report-manager", space)
    received_item(space, quantity=2)
    received_item(space, kind=ToBuyItem.Kind.PRINTING, quantity=5)
    client = authenticated_client(actor)
    key = "procurement-performance"

    preview = client.get(reverse("analytics-generic", args=[space.pk, key]))
    assert preview.status_code == 200, preview.data
    assert [row["kind"] for row in preview.data["typed_rows"]] == ["hardware"]

    export = reverse("report-export", args=[space.pk, key])
    csv_response = client.get(export, {"format": "csv"})
    assert csv_response.status_code == 200
    assert [row["kind"] for row in csv.DictReader(io.StringIO(csv_response.content.decode()))] == ["hardware"]

    xlsx_response = client.get(export, {"format": "xlsx"})
    assert xlsx_response.status_code == 200
    book = load_workbook(io.BytesIO(xlsx_response.content), read_only=True)
    header, *rows = book.active.values
    assert [row[header.index("kind")] for row in rows] == ["hardware"]


@pytest.mark.django_db(transaction=True)
def test_purchase_lifecycle_audits_sequential_transitions_and_retains_received_record():
    space = make_space("purchase-lifecycle")
    actor = make_inventory_manager("purchase-lifecycle-manager", space)
    client = authenticated_client(actor)
    list_url = f"/api/v1/procurement/makerspace/{space.pk}/to-buy"
    list_url += "?strict_lifecycle=true"
    assert client.post(list_url, {"name": "Restock", "status": "ordered"}, format="json").status_code == 400
    response = client.post(list_url, {"name": "Restock", "quantity": 1}, format="json")
    assert response.status_code == 201, response.data
    item = ToBuyItem.objects.get(pk=response.data["id"])
    detail_url = f"/api/v1/procurement/to-buy/{item.pk}"
    detail_url += "?strict_lifecycle=true"
    assert client.patch(detail_url, {"status": "received"}, format="json").status_code == 400
    for status in ("approved", "ordered", "received"):
        assert client.patch(detail_url, {"status": status, "actual_unit_cost": "25.00"}, format="json").status_code == 200
    assert client.delete(detail_url).status_code == 400
    assert client.patch(detail_url, {"status": "ordered"}, format="json").status_code == 400

    event = AuditLog.objects.filter(action="procurement.item_updated", target_id=str(item.pk)).latest("id")
    assert event.meta["before"]["status"] == "ordered"
    assert event.meta["after"]["status"] == "received"
    assert event.meta["after"]["actual_unit_cost"] == "25.00"
    assert event.meta["after"]["purchaser_id"] == actor.pk


@pytest.mark.parametrize("supplied_quantity", [1, 3])
@pytest.mark.django_db(transaction=True)
def test_legacy_purchase_accepts_later_state_changes_and_a_single_receipt(supplied_quantity):
    space = make_space("legacy-purchase")
    actor = make_inventory_manager("legacy-purchase-manager", space)
    client = authenticated_client(actor)
    list_url = f"/api/v1/procurement/makerspace/{space.pk}/to-buy"
    response = client.post(list_url, {"name": "Restock", "status": "ordered", "quantity": 2}, format="json")
    assert response.status_code == 201, response.data
    assert response.data["status"] == "ordered"
    assert response.data["ordered_at"] is not None
    item = ToBuyItem.objects.get(pk=response.data["id"])
    detail = reverse("procurement:to-buy-detail", args=[item.pk])
    for status in ("requested", "received"):
        changed = client.patch(detail, {"status": status}, format="json")
        assert changed.status_code == 200, changed.data
    assert changed.data["status"] == "received"
    assert changed.data["received_at"] is not None

    destination = product(space)
    payload = {"mode": "topup", "product_id": destination.pk, "quantity": supplied_quantity}
    moved = client.post(move_inventory_url(item), payload, format="json")
    assert moved.status_code == 200, moved.data
    assert moved.data["moved_to_inventory_at"] is not None
    assert moved.data["resulting_product"] == destination.pk
    assert moved.data["inventory_received_quantity"] == supplied_quantity
    assert client.post(move_inventory_url(item), payload, format="json").status_code == 400

    amended = client.patch(detail, {"actual_unit_cost": "25.00"}, format="json")
    assert amended.status_code == 200, amended.data
    assert amended.data["actual_unit_cost"] == "25.00"
    assert client.delete(detail).status_code == 204
    assert not ToBuyItem.objects.filter(pk=item.pk).exists()
    destination.refresh_from_db()
    assert destination.available_quantity == 2 + supplied_quantity
    event = AuditLog.objects.get(action="procurement.item_removed", target_id=str(item.pk))
    assert event.meta["before"]["actual_unit_cost"] == "25.00"


def test_printing_move_refuses_an_item_retagged_after_admission():
    from tests.test_procurement_machine_type_scope import printing_item, scoped_manager, type_for

    space = make_space("receipt-locked-retag")
    original, other = type_for(space, "cutter"), type_for(space, "printer")
    actor = scoped_manager(space, "receipt-type-manager", types=[original])
    admitted = printing_item(space, "Supply", original, status=ToBuyItem.Status.RECEIVED)
    ToBuyItem.objects.filter(pk=admitted.pk).update(machine_type=other)

    with pytest.raises(Http404):
        services.move_to_printing(actor, admitted, target="spool", data={})

    admitted.refresh_from_db()
    assert admitted.moved_to_inventory_at is None

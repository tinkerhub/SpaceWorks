from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.db import transaction
from django.http import Http404

from apps.audit.models import AuditLog
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from tests.return_helpers import make_member, make_product, make_space
from tests.test_issue import make_accepted_request

pytestmark = pytest.mark.django_db


def test_short_handover_releases_unused_reservation():
    space = make_space("short-stock")
    product = make_product(space)
    request = make_accepted_request(space, product, 5)
    make_accepted_request(space, product, 2)
    item = request.items.get()

    with transaction.atomic():
        released = availability.issue_items(
            request,
            rejects_by_item={item.pk: (1, availability.REJECT_NEEDS_FIX)},
            issue_quantities={item.pk: 2},
        )

    product.refresh_from_db()
    item.refresh_from_db()
    assert released == {item.pk: 2}
    assert (product.available_quantity, product.reserved_quantity, product.issued_quantity) == (5, 2, 2)
    assert (product.total_quantity, product.needs_fix_quantity) == (10, 1)
    assert (item.accepted_quantity, item.issued_quantity, item.needs_fix_quantity) == (5, 2, 1)


@pytest.mark.parametrize("quantity", [-1, 3, 1.5, True])
def test_short_handover_refuses_quantities_outside_the_accepted_balance(quantity):
    space = make_space("short-invalid")
    product = make_product(space)
    request = make_accepted_request(space, product, 3)
    item = request.items.get()

    with pytest.raises(availability.InsufficientStock), transaction.atomic():
        availability.issue_items(
            request,
            rejects_by_item={item.pk: (1, availability.REJECT_REMOVE)},
            issue_quantities={item.pk: quantity},
        )

    product.refresh_from_db()
    assert (product.available_quantity, product.reserved_quantity, product.issued_quantity) == (7, 3, 0)


def test_native_archive_preserves_stock_written_after_form_read():
    space = make_space("control-archive")
    actor = make_member("control-archiver", space)
    product = make_product(space)
    stale = InventoryProduct.objects.get(pk=product.pk)
    make_accepted_request(space, product, 2)
    stale.is_archived = True
    form = SimpleNamespace(fields={"is_archived": None}, changed_data=["is_archived"], cleaned_data={})

    admin.site.get_model_admin(InventoryProduct).save_model(
        SimpleNamespace(user=actor), stale, form, change=True,
    )

    product.refresh_from_db()
    assert product.is_archived
    assert (product.available_quantity, product.reserved_quantity) == (8, 2)
    event = AuditLog.objects.get(action="control.object_updated")
    assert event.meta["detail"]["before"]["is_archived"] is False
    assert event.meta["detail"]["after"]["is_archived"] is True
    assert event.meta["detail"]["after"]["reserved_quantity"] == 2


def test_locked_asset_lookup_and_retirement_refuse_a_stale_admission():
    source = make_space("stale-source")
    destination = make_space("stale-destination")
    actor = make_member("stale-manager", source)
    original = make_product(source, tracking_mode=TrackingMode.INDIVIDUAL)
    target = make_product(destination, tracking_mode=TrackingMode.INDIVIDUAL)
    asset = InventoryAsset.objects.create(
        makerspace=source, product=original, asset_tag="stale-1",
        status=InventoryAsset.Status.AVAILABLE,
    )
    InventoryAsset.objects.filter(pk=asset.pk).update(makerspace=destination, product=target)

    for operation in (availability.lock_asset_for_inventory_edit, availability.retire_asset):
        with pytest.raises(Http404), transaction.atomic():
            operation(asset, actor)
    asset.refresh_from_db()
    assert asset.status == InventoryAsset.Status.AVAILABLE
    assert asset.makerspace == destination


def test_quantity_shelf_precondition_prevents_repeat_and_audits_locked_balances():
    space = make_space("stock-shelf-audit")
    actor = make_member("stock-shelf-manager", space)
    product = make_product(space)

    with transaction.atomic():
        availability.move_available_to_needs_fix(product, 2, expected_source=10, actor=actor)
    with pytest.raises(availability.StaleStockCount), transaction.atomic():
        availability.move_available_to_needs_fix(product, 2, expected_source=10, actor=actor)

    event = AuditLog.objects.get(action="inventory.needs_fix_shelve")
    assert event.meta["before"]["available_quantity"] == 10
    assert event.meta["after"]["available_quantity"] == 8
    assert event.meta["after"]["needs_fix_quantity"] == 2


def test_manual_count_audit_records_locked_before_and_after():
    space = make_space("stock-quantity-audit")
    actor = make_member("stock-quantity-manager", space)
    product = make_product(space)
    availability.adjust_manual_quantities(
        product, expected={"available_quantity": 10}, delta_available=-3,
        delta_damaged=1, delta_lost=0, reason="Verified shelf count", actor=actor,
    )
    event = AuditLog.objects.get(action="inventory.quantity_adjusted")
    assert event.meta["before"]["available_quantity"] == 10
    assert event.meta["after"]["available_quantity"] == 7
    assert event.meta["after"]["damaged_quantity"] == 1
    assert event.meta["after"]["total_quantity"] == 8


def test_short_unit_handover_releases_unscanned_units_without_rejecting_them():
    space = make_space("short-unit")
    product = make_product(
        space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=3, available_quantity=3,
    )
    units = [
        InventoryAsset.objects.create(makerspace=space, product=product, asset_tag=f"short-{unit}")
        for unit in range(3)
    ]
    request = make_accepted_request(space, product, 3)
    item = request.items.get()

    with transaction.atomic():
        issued, rejected = InventoryAsset.objects.select_for_update().filter(
            pk__in=[units[0].pk, units[1].pk],
        ).order_by("pk")
        released = availability.issue_items(
            request, rejected_assets_by_item={item.pk: [(rejected, availability.REJECT_REMOVE)]},
            issue_quantities={item.pk: 1},
        )
        # The request workflow, not the bucket service, records the issued asset link/status.
        issued.status = InventoryAsset.Status.ISSUED
        issued.save(update_fields=["status"])

    assert released == {item.pk: 1}
    product.refresh_from_db()
    assert (product.available_quantity, product.reserved_quantity, product.issued_quantity) == (1, 0, 1)
    assert (product.total_quantity, product.damaged_quantity) == (3, 1)
    units[2].refresh_from_db()
    assert units[2].status == InventoryAsset.Status.AVAILABLE

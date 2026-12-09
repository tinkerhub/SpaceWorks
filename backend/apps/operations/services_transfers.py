from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts import rbac
from apps.admin_api.permissions import require_action
from apps.audit import services as audit
from apps.inventory import availability
from apps.inventory.models import Category, InventoryAsset, InventoryProduct, TrackingMode
from apps.inventory.stock_audit import stock_snapshot
from apps.makerspaces import limits
from apps.makerspaces.guards import require_module
from apps.makerspaces.models import Makerspace
from apps.operations.models import InventoryAdjustment, StockTransfer, StockTransferLine
from apps.operations.services_shared import _container
from apps.operations.services_transfer_splits import move_quantity_stock
from apps.operations.transfer_admission import (
    assert_asset_transferable,
    first_locked_destination,
    lock_transfer_products,
    prior_transfer,
    transfer_fingerprint,
)

def apply_stock_transfer(actor, makerspace, data):
    with transaction.atomic():
        destination_makerspace_id = data.get("destination_makerspace_id") or makerspace.id
        is_cross = destination_makerspace_id != makerspace.id
        # Both ends must have the module installed, re-checked under their row locks
        # (taken in id order) so a concurrent uninstall at either end cannot slip in.
        _lock_transfer_spaces(makerspace.pk, destination_makerspace_id)
        if is_cross:
            require_action(actor, rbac.Action.TRANSFER_STOCK, makerspace.pk)
            require_action(actor, rbac.Action.TRANSFER_STOCK, destination_makerspace_id)
        else:
            require_action(actor, rbac.Action.EDIT_INVENTORY, makerspace.pk)
        fingerprint = transfer_fingerprint(data, destination_makerspace_id)
        supplied_key = data.get("idempotency_key")
        key = str(supplied_key) if supplied_key is not None else None
        # A keyless 1.0.0 submission can be an intentionally identical second move.
        if key is not None:
            previous = prior_transfer(actor, makerspace, key, fingerprint)
            if previous is not None:
                return previous
        source = _container(data.get("source_container_id"), makerspace.id)
        # For a cross-makerspace move the destination container lives in the
        # destination makerspace; intra-makerspace keeps it in the same one.
        destination = _container(
            data.get("destination_container_id"),
            destination_makerspace_id if is_cross else makerspace.id,
        )
        locked_ids = lock_transfer_products(
            data["lines"], makerspace.pk, destination_makerspace_id, destination,
        )
        transfer = StockTransfer.objects.create(
            makerspace=makerspace,
            source_container=source,
            destination_container=destination,
            source_makerspace=makerspace,
            destination_makerspace_id=destination_makerspace_id,
            created_by=actor,
            reason=data["reason"],
            applied_at=timezone.now(),
        )
        movements = []
        receipts = []
        for line_data in data["lines"]:
            if is_cross:
                movement, receipt = _apply_cross_makerspace_line(
                    actor, transfer, makerspace, destination_makerspace_id, destination,
                    line_data, locked_ids,
                )
                movements.append(movement)
                receipts.append(receipt)
            else:
                movements.append(_apply_intra_makerspace_line(
                    actor, transfer, makerspace, source, destination, line_data, locked_ids,
                ))
        audit.record(
            actor, "stock_transfer.applied", makerspace=makerspace, target=transfer,
            meta={"idempotency_key": key, "fingerprint": fingerprint, "lines": movements},
        )
        if is_cross:
            destination_makerspace = Makerspace.objects.get(pk=destination_makerspace_id)
            audit.record(
                actor, "stock_transfer.received", makerspace=destination_makerspace,
                target=transfer, meta={"source_makerspace_id": makerspace.id, "lines": receipts},
            )
        return transfer


def _lock_transfer_spaces(*space_ids):
    spaces = list(Makerspace.objects.select_for_update(no_key=True).filter(
        pk__in=space_ids,
    ).order_by("pk"))
    if len(spaces) != len(set(space_ids)):
        raise Http404
    for space in spaces:
        require_module(space, "stock_transfers")


def _apply_intra_makerspace_line(actor, transfer, makerspace, source, destination, data, locked_ids):
    if data.get("asset_id"):
        return _relocate_asset(actor, transfer, source, destination, data)
    quantity = data.get("quantity", 1)
    product = get_object_or_404(InventoryProduct, pk=data["product_id"], makerspace=makerspace)
    _assert_source_box(product, source)
    old_box = product.box_id
    old_stock = stock_snapshot(product)
    destination_product, destination_stock = move_quantity_stock(product, destination, quantity, locked_ids)

    line = StockTransferLine.objects.create(
        transfer=transfer, product=product, quantity=quantity, notes=data.get("notes", ""),
    )
    adjustment_ids = [_adjustment(actor, transfer, product, delta=-quantity if destination_stock else 0).pk]
    if destination_stock:
        adjustment_ids.append(_adjustment(actor, transfer, destination_product, delta=quantity).pk)
    product.refresh_from_db()
    return {
        "line_id": line.pk, "product_id": product.pk, "destination_product_id": destination_product.pk,
        "source_box_id": old_box, "destination_box_id": destination.pk if destination else None,
        "quantity": quantity, "delta_available": -quantity if destination_stock else 0,
        "destination_delta_available": quantity if destination_stock else 0,
        "before": old_stock, "after": stock_snapshot(product), "adjustment_ids": adjustment_ids,
        "destination_stock": destination_stock,
    }


def _relocate_asset(actor, transfer, source, destination, data):
    if data.get("quantity", 1) != 1:
        raise ValidationError({"quantity": "An asset line must have quantity 1."})
    asset = get_object_or_404(
        InventoryAsset.objects.select_related("product"),
        pk=data["asset_id"], makerspace_id=transfer.makerspace_id,
        product__makerspace_id=transfer.makerspace_id,
    )
    if source and asset.box_id != source.id:
        raise ValidationError({"asset_id": "Asset is not in the source container."})
    old_status, old_box = asset.status, asset.box_id
    supplied_status = data.get("from_status")
    if supplied_status and old_status != supplied_status:
        raise ValidationError({"from_status": "Asset is not currently in this status."})
    new_status = data.get("to_status") or old_status
    assert_asset_transferable(asset, data.get("to_status"))
    before = stock_snapshot(asset.product)
    if new_status != old_status:
        try:
            availability.move_asset_status(asset, new_status)
        except availability.InsufficientStock as exc:
            raise ValidationError({"to_status": str(exc)}) from exc
    asset.box = destination
    asset.save(update_fields=["box", "updated_at"])
    line = StockTransferLine.objects.create(
        transfer=transfer, asset=asset, quantity=1, from_status=old_status,
        to_status=new_status, notes=data.get("notes", ""),
    )
    asset.product.refresh_from_db()
    after = stock_snapshot(asset.product)
    adjustment = InventoryAdjustment.objects.create(
        makerspace_id=transfer.makerspace_id, transfer=transfer, asset=asset,
        reason=transfer.reason, created_by=actor,
        delta_available=after["available_quantity"] - before["available_quantity"],
        delta_damaged=after["damaged_quantity"] - before["damaged_quantity"],
        delta_lost=after["lost_quantity"] - before["lost_quantity"],
    )
    return {
        "line_id": line.pk, "asset_id": asset.pk, "product_id": asset.product_id,
        "source_box_id": old_box, "destination_box_id": asset.box_id,
        "before": {"status": old_status, **before}, "after": {"status": new_status, **after},
        "adjustment_ids": [adjustment.pk],
    }


def _assert_source_box(product, source):
    if source and product.box_id != source.pk:
        raise ValidationError({"product_id": "Product is not in the source container."})


def _adjustment(actor, transfer, product, *, delta):
    return InventoryAdjustment.objects.create(
        makerspace_id=product.makerspace_id, transfer=transfer, product=product,
        delta_available=delta, reason=transfer.reason, created_by=actor,
    )


def _apply_cross_makerspace_line(
    actor, transfer, source_makerspace, dest_makerspace_id, dest_container, line_data, locked_ids
):
    """Actually move available quantity stock from one makerspace to another.

    Quantity is decremented on the source product and credited to a find-or-create
    product matched by name, container and local category in the destination.
    Individual-tracked products / explicit asset lines are rejected: relocating units also
    means re-scoping their asset rows + QR codes across tenants, which is out of
    scope here — move quantity stock instead."""
    if line_data.get("asset_id"):
        raise ValidationError(
            {"asset_id": "Individual asset units cannot be moved across makerspaces; transfer quantity stock instead."}
        )
    quantity = line_data.get("quantity") or 1
    src = get_object_or_404(
        InventoryProduct,
        pk=line_data["product_id"],
        makerspace=source_makerspace,
    )
    _assert_source_box(src, transfer.source_container)
    if src.tracking_mode == TrackingMode.INDIVIDUAL:
        raise ValidationError(
            {"product_id": "Individual-tracked products cannot be moved across makerspaces yet."}
        )
    if quantity > src.available_quantity:
        raise ValidationError({"quantity": "Cannot transfer more than the available stock."})

    # Category primary keys are tenant-local; only a matching slug identifies a
    # counterpart. Without one, consistently match/create uncategorized inventory.
    dest_category_id = None
    if src.category_id:
        dest_category_id = Category.objects.filter(
            makerspace_id=dest_makerspace_id, slug=src.category.slug
        ).values_list("id", flat=True).first()
    dest_queryset = InventoryProduct.objects.filter(
        makerspace_id=dest_makerspace_id,
        name__iexact=src.name,
        category_id=dest_category_id,
        box=dest_container,
        is_archived=False,
    )
    dest = first_locked_destination(dest_queryset, locked_ids)
    if dest is not None and dest.tracking_mode == TrackingMode.INDIVIDUAL:
        # Crediting quantity onto an individual-tracked product would create phantom
        # units with no backing InventoryAsset/QR rows. Refuse instead of corrupting.
        raise ValidationError(
            {"product_id": "Destination already has an individual-tracked product with this name."}
        )
    if dest is None:
        # A new destination product counts against the DESTINATION's managed quota
        # (no-op on self-hosts); its makerspace row is already locked above.
        limits.check_quota(Makerspace.objects.get(pk=dest_makerspace_id), "products", adding=1)
        dest = InventoryProduct.objects.create(
            makerspace_id=dest_makerspace_id,
            name=src.name,
            description=src.description,
            category_id=dest_category_id,
            tracking_mode=TrackingMode.QUANTITY,
            box=dest_container,
            total_quantity=0,
            available_quantity=0,
            # Don't auto-publish into the destination's public catalog; the
            # receiving makerspace opts in explicitly.
            is_public=False,
        )
        locked_ids.add(dest.pk)
    before_source = stock_snapshot(src)
    before_destination = stock_snapshot(dest)
    src, dest = availability.transfer_available_quantity(src, dest, quantity)
    line = StockTransferLine.objects.create(
        transfer=transfer, product=src, quantity=quantity,
        notes=line_data.get("notes", "") or f"Moved to makerspace #{dest_makerspace_id} product #{dest.id}",
    )
    debit = _adjustment(actor, transfer, src, delta=-quantity)
    credit = _adjustment(actor, transfer, dest, delta=quantity)
    return (
        {
            "line_id": line.pk, "product_id": src.pk, "source_box_id": src.box_id,
            "delta_available": -quantity, "before": before_source, "after": stock_snapshot(src),
            "adjustment_ids": [debit.pk],
        },
        {
            "line_id": line.pk, "product_id": dest.pk, "destination_box_id": dest.box_id,
            "delta_available": quantity, "before": before_destination, "after": stock_snapshot(dest),
            "adjustment_ids": [credit.pk],
        },
    )

from rest_framework.exceptions import ValidationError

from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.operations.models import (
    InventoryAdjustment,
    StocktakeLedgerEntry,
    StocktakeLine,
)


class StocktakeLineSkipped(ValidationError):
    """One counted line can no longer be applied as counted.

    Its subject changed after the count (an asset was reserved/issued, stock moved, the
    item left the box), or the line has no adjustment to make (condition unknown). Apply
    skips such a line and records why; any other ValidationError is a malformed line and
    still refuses the whole apply. It subclasses ValidationError, so the count-time
    callers that share these checks keep answering 400.
    """


def skipped_reason(exc):
    detail = exc.detail
    if isinstance(detail, dict):
        detail = next(iter(detail.values()), "")
    if isinstance(detail, list):
        detail = detail[0] if detail else ""
    return str(detail)


def _product_expected(product, condition):
    if condition == StocktakeLine.Condition.AVAILABLE:
        return product.available_quantity
    if condition == StocktakeLine.Condition.DAMAGED:
        return product.damaged_quantity
    if condition == StocktakeLine.Condition.LOST:
        return product.lost_quantity
    return 0


def _asset_bucket(status):
    return {
        InventoryAsset.Status.AVAILABLE: StocktakeLedgerEntry.Bucket.AVAILABLE,
        InventoryAsset.Status.DAMAGED: StocktakeLedgerEntry.Bucket.DAMAGED,
        InventoryAsset.Status.LOST: StocktakeLedgerEntry.Bucket.LOST,
    }.get(status)


def _asset_new_status(line):
    if line.counted_quantity == 0:
        return InventoryAsset.Status.LOST
    if line.condition == StocktakeLine.Condition.DAMAGED:
        return InventoryAsset.Status.DAMAGED
    if line.condition == StocktakeLine.Condition.LOST:
        return InventoryAsset.Status.LOST
    return InventoryAsset.Status.AVAILABLE


def _validate_line_scope(stocktake, line):
    if line.product_id and line.product.makerspace_id != stocktake.makerspace_id:
        raise ValidationError("Stocktake line product belongs to another makerspace.")
    if line.product_id and not line.asset_id and line.product.tracking_mode == TrackingMode.INDIVIDUAL:
        # The count refuses product lines on unit-tracked items, so the item was converted
        # after it was counted: skip the line rather than write it onto unit-backed buckets.
        raise StocktakeLineSkipped(
            "The item was converted to unit tracking after it was counted; count its units instead."
        )
    if line.asset_id:
        if line.asset.makerspace_id != stocktake.makerspace_id:
            # Only an asset move after the count can cause this; the count checked it.
            raise StocktakeLineSkipped("The asset moved to another makerspace after it was counted.")
        if line.asset.product_id != line.product_id and line.product_id is not None:
            raise ValidationError("Stocktake line asset and product do not match.")
        _validate_asset_count(line.asset, line.counted_quantity)
    if line.container_id and line.container.makerspace_id != stocktake.makerspace_id:
        raise ValidationError("Stocktake line container belongs to another makerspace.")
    _validate_line_container(stocktake, line.container)
    _validate_item_container(stocktake, line.container, product=line.product, asset=line.asset)


def _validate_line_container(stocktake, container):
    if not stocktake.container_id:
        return
    # Container-scoped stocktakes are exact: child boxes are out of scope unless
    # they are counted by their own stocktake scoped to that child box.
    if container is None or container.pk != stocktake.container_id:
        raise ValidationError({"container_id": "Count line must match the stocktake container."})


def _validate_item_container(stocktake, container, *, product=None, asset=None):
    scope = stocktake.container or container
    if scope is None:
        return
    if product is not None and product.box_id != scope.id:
        raise StocktakeLineSkipped({"product_id": "Product is outside the stocktake container."})
    if asset is not None and asset.box_id != scope.id:
        raise StocktakeLineSkipped({"asset_id": "Asset is outside the stocktake container."})


def _reject_duplicate_line(stocktake, product, asset, condition, container):
    lines = StocktakeLine.objects.filter(stocktake=stocktake)
    if asset is not None:
        if lines.filter(asset=asset).exists():
            raise ValidationError("Asset has already been counted in this stocktake.")
        return
    duplicates = lines.filter(product=product, condition=condition)
    duplicates = duplicates.filter(container=container) if container else duplicates.filter(container__isnull=True)
    if duplicates.exists():
        raise ValidationError("Product bucket has already been counted in this stocktake.")


def _lock_stocktake_subjects(lines):
    # Handover locks asset rows before product rows. Take each set in PK order
    # before individual line savepoints so they cannot acquire conflicting locks.
    assets = list(InventoryAsset.objects.select_for_update().filter(
        pk__in={line.asset_id for line in lines if line.asset_id},
    ).order_by("pk").values_list("product_id", flat=True))
    list(InventoryProduct.objects.select_for_update().filter(
        pk__in=set(assets) | {line.product_id for line in lines if line.product_id},
    ).order_by("pk").values_list("pk", flat=True))


def _validate_line_fresh(stocktake, line, snapshot):
    if line.condition == StocktakeLine.Condition.UNKNOWN:
        raise StocktakeLineSkipped("Unknown stocktake condition cannot be applied.")
    asset = line.asset
    product = asset.product if asset else line.product
    if product.makerspace_id != stocktake.makerspace_id:
        raise StocktakeLineSkipped("The item moved to another makerspace after it was counted.")
    subject = asset or product
    if snapshot is not None and (
        subject.box_id != snapshot["box_id"]
        or product.pk != snapshot["product_id"]
        or (asset and asset.status != snapshot["asset_status"])
    ):
        raise StocktakeLineSkipped("Stocktake line is stale; recount before applying.")
    # Counts from 1.0.0 only recorded the expected quantity in the selected bucket.
    current = int(_asset_bucket(asset.status) == line.condition) if asset else _product_expected(product, line.condition)
    if current != line.expected_quantity:
        raise StocktakeLineSkipped("Stocktake line is stale; recount before applying.")
    return product


def _validate_product_count(product):
    if product.tracking_mode == TrackingMode.INDIVIDUAL:
        raise ValidationError(
            {"product_id": "Individual-tracked products must be counted by asset unit; scan or select an asset."}
        )


def _validate_asset_count(asset, counted_quantity):
    if counted_quantity not in (0, 1):
        raise ValidationError({"counted_quantity": "Asset stocktake counts must be 0 or 1."})
    if _asset_bucket(asset.status) is None:
        raise StocktakeLineSkipped(
            {"asset_id": "Only available, damaged, or lost assets can be stocktaken."}
        )


def _ledger_entries_for_line(actor, stocktake, line):
    if line.condition == StocktakeLine.Condition.UNKNOWN:
        raise StocktakeLineSkipped("Unknown stocktake condition cannot be applied.")
    if line.asset_id:
        return _asset_ledger_entries(actor, stocktake, line)
    if line.variance_quantity == 0:
        return []
    return [
        _create_ledger_entry(
            actor,
            stocktake,
            line,
            bucket=line.condition,
            delta=line.variance_quantity,
        )
    ]


def _asset_ledger_entries(actor, stocktake, line):
    asset = line.asset
    old_status = asset.status
    new_status = _asset_new_status(line)
    entries = []
    old_bucket = _asset_bucket(old_status)
    new_bucket = _asset_bucket(new_status)
    if old_bucket is None or new_bucket is None:
        raise StocktakeLineSkipped("Stocktake line asset is no longer stocktakeable; recount before applying.")
    if old_bucket == new_bucket:
        return entries
    if old_bucket:
        entries.append(_create_ledger_entry(actor, stocktake, line, bucket=old_bucket, delta=-1, old_status=old_status, new_status=new_status))
    if new_bucket:
        entries.append(_create_ledger_entry(actor, stocktake, line, bucket=new_bucket, delta=1, old_status=old_status, new_status=new_status))
    asset.status = new_status
    asset.save(update_fields=["status", "updated_at"])
    return entries


def _create_ledger_entry(actor, stocktake, line, *, bucket, delta, old_status="", new_status=""):
    return StocktakeLedgerEntry.objects.create(
        makerspace=stocktake.makerspace,
        stocktake=stocktake,
        line=line,
        product=line.product or (line.asset.product if line.asset_id else None),
        asset=line.asset,
        bucket=bucket,
        delta=delta,
        old_asset_status=old_status,
        new_asset_status=new_status,
        reason=f"Stocktake #{stocktake.id}: {line.notes}".strip(),
        created_by=actor,
    )


def _apply_ledger_entries(entries):
    for entry in entries:
        product = InventoryProduct.objects.select_for_update().get(pk=entry.product_id)
        kwargs = {}
        if entry.bucket == StocktakeLedgerEntry.Bucket.AVAILABLE:
            kwargs["delta_available"] = entry.delta
        elif entry.bucket == StocktakeLedgerEntry.Bucket.DAMAGED:
            kwargs["delta_damaged"] = entry.delta
        elif entry.bucket == StocktakeLedgerEntry.Bucket.LOST:
            kwargs["delta_lost"] = entry.delta
        try:
            availability.apply_stocktake_delta(product, **kwargs)
        except availability.InsufficientStock:
            raise StocktakeLineSkipped("Stocktake adjustment would make inventory negative.")


def _record_adjustment(actor, stocktake, line, entries):
    if not entries:
        return
    deltas = {entry.bucket: entry.delta for entry in entries}
    InventoryAdjustment.objects.create(
        makerspace=stocktake.makerspace,
        stocktake=stocktake,
        product=line.product or (line.asset.product if line.asset_id else None),
        asset=line.asset,
        delta_available=deltas.get(StocktakeLedgerEntry.Bucket.AVAILABLE, 0),
        delta_damaged=deltas.get(StocktakeLedgerEntry.Bucket.DAMAGED, 0),
        delta_lost=deltas.get(StocktakeLedgerEntry.Bucket.LOST, 0),
        reason=f"Stocktake #{stocktake.id}: {line.notes}".strip(),
        created_by=actor,
    )

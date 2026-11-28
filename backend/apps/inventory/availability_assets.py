from django.db import connection
from django.db.models import Count

from apps.inventory.availability_types import InsufficientStock
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode


ASSET_QUANTITY_BUCKETS = {
    InventoryAsset.Status.AVAILABLE: "available_quantity",
    InventoryAsset.Status.RESERVED: "reserved_quantity",
    InventoryAsset.Status.ISSUED: "issued_quantity",
    InventoryAsset.Status.DAMAGED: "damaged_quantity",
    InventoryAsset.Status.LOST: "lost_quantity",
    InventoryAsset.Status.MAINTENANCE: "needs_fix_quantity",
}

ASSET_QUANTITY_FIELDS = tuple(dict.fromkeys(ASSET_QUANTITY_BUCKETS.values()))


def reconcile_individual_product_from_assets(product):
    """Make individual-tracked product buckets match serialized asset rows.

    Reservations are the one bucket asset rows do not carry: accepting a request moves
    units available -> reserved on the product but leaves the asset rows AVAILABLE until
    handover (see `assert_individual_assets_available`). Those unmarked reservations are
    kept and carved out of the AVAILABLE rows instead of being reset to zero -- wiping
    them made every later issue of the accepted request fail on "insufficient reserved".
    The caller must hold the product row lock.
    """
    if product.tracking_mode != TrackingMode.INDIVIDUAL:
        return product

    counts = {field: 0 for field in ASSET_QUANTITY_FIELDS}
    for row in (
        InventoryAsset.objects.filter(product_id=product.pk)
        .values("status")
        .annotate(count=Count("id"))
    ):
        bucket = ASSET_QUANTITY_BUCKETS.get(row["status"])
        if bucket:
            counts[bucket] += row["count"]

    total = sum(counts.values())
    unmarked_reserved = max(product.reserved_quantity - counts["reserved_quantity"], 0)
    if unmarked_reserved > counts["available_quantity"]:
        raise InsufficientStock(
            f"Product {product.pk} has {unmarked_reserved} reserved units but only "
            f"{counts['available_quantity']} available assets to hold them."
        )
    counts["available_quantity"] -= unmarked_reserved
    counts["reserved_quantity"] += unmarked_reserved

    changed = []
    for field, value in counts.items():
        if getattr(product, field) != value:
            setattr(product, field, value)
            changed.append(field)
    if product.total_quantity != total:
        product.total_quantity = total
        changed.append("total_quantity")

    if changed:
        product.save(update_fields=[*changed, "updated_at"])
    return product


def move_asset_status(asset, new_status):
    """Move one serialized asset between product quantity buckets.

    The caller must already be inside transaction.atomic() and hold the asset row
    lock. This service locks the product row before changing bucket counts.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("move_asset_status must be called inside transaction.atomic().")
    old_status = asset.status
    if old_status == new_status:
        return asset
    old_bucket = ASSET_QUANTITY_BUCKETS.get(old_status)
    new_bucket = ASSET_QUANTITY_BUCKETS.get(new_status)
    if old_bucket is None or new_bucket is None:
        raise InsufficientStock(
            "Asset status transition is not backed by inventory quantity buckets."
        )

    product = InventoryProduct.objects.select_for_update().get(pk=asset.product_id)
    reconcile_individual_product_from_assets(product)
    old_value = getattr(product, old_bucket)
    if old_value < 1:
        raise InsufficientStock(
            f"Product {product.pk} has no {old_bucket} stock to move."
        )
    setattr(product, old_bucket, old_value - 1)
    setattr(product, new_bucket, getattr(product, new_bucket) + 1)
    product.save(update_fields=[old_bucket, new_bucket, "updated_at"])
    asset.status = new_status
    asset.save(update_fields=["status", "updated_at"])
    return asset


_RETIRE_BLOCKED = {InventoryAsset.Status.RESERVED, InventoryAsset.Status.ISSUED}


def retire_asset(asset, actor):
    """Take one serialized unit out of inventory for good and revoke its QR.

    RETIRED is outside every quantity bucket, so the product total drops by one after
    the reconcile. Lock order follows handover: QR rows, the asset row, then the
    product row. The caller must be inside transaction.atomic() and should already
    hold the makerspace module lock. Raises InsufficientStock with an actionable
    message on every refusal.
    """
    from apps.audit import services as audit
    from apps.inventory.asset_qr_revocation import (
        lock_active_asset_qrs,
        refuse_if_on_active_loan,
        revoke_locked_asset_qrs,
    )

    if not connection.in_atomic_block:
        raise RuntimeError("retire_asset must be called inside transaction.atomic().")
    qrs = lock_active_asset_qrs(asset.makerspace_id, [asset.pk])
    locked = (
        InventoryAsset.objects.select_for_update(of=("self",))
        .select_related("product", "makerspace")
        .get(pk=asset.pk)
    )
    tag = locked.asset_tag
    if locked.product.tracking_mode != TrackingMode.INDIVIDUAL:
        raise InsufficientStock("Only units of individually tracked items can be retired.")
    if locked.status == InventoryAsset.Status.RETIRED:
        raise InsufficientStock(f"Unit {tag} is already retired.")
    if locked.status in _RETIRE_BLOCKED:
        raise InsufficientStock(
            f"Unit {tag} is {locked.status} on an open request. Retire it after it is returned."
        )
    refuse_if_on_active_loan(
        locked.makerspace, qrs,
        lambda _qr: f"Unit {tag} is on an open loan. Retire it after it is returned.",
    )

    product = InventoryProduct.objects.select_for_update().get(pk=locked.product_id)
    reconcile_individual_product_from_assets(product)
    if locked.status == InventoryAsset.Status.AVAILABLE and product.available_quantity < 1:
        raise InsufficientStock(
            f"Every available unit of {product.name} is held for an accepted request. "
            "Retire this unit after the request is issued or cancelled."
        )
    previous_status = locked.status
    locked.status = InventoryAsset.Status.RETIRED
    locked.save(update_fields=["status", "updated_at"])
    revoked = revoke_locked_asset_qrs(actor, locked.makerspace, qrs, reason="asset_retired")
    reconcile_individual_product_from_assets(product)
    audit.record(
        actor,
        "asset.retired",
        makerspace=locked.makerspace,
        target=locked,
        meta={
            "product_id": product.pk,
            "asset_tag": tag,
            "previous_status": previous_status,
            "revoked_qr_ids": revoked,
            "total_quantity": product.total_quantity,
        },
    )
    return locked

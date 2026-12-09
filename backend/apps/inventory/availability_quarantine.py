"""Problem-report quarantine: units returned with a reported problem wait on the shelf.

A public self-checkout return that reports a problem must not put the units straight
back into `available` -- another member could check the broken tool out before staff
triage it. The return parks them in `needs_fix` instead (asset rows MAINTENANCE, the
same bucket the to-be-fixed shelf uses), which removes them from self-checkout, and
triage later settles that quarantine into available / damaged / lost or leaves it on
the shelf.
"""

from django.db import connection
from django.db.models import Sum

from apps.inventory.availability_quantities import move_available_to_triage_bucket
from apps.inventory.availability_types import InsufficientStock
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.inventory.stock_audit import stock_snapshot


def quarantine_returned(product, quantity, assets=()):
    """Move `quantity` returned units issued -> needs_fix (asset rows -> MAINTENANCE).

    The caller holds the product row lock (it passes the locked instance, as for
    `return_to_available`) and, for individual products, the locks of `assets`, which
    must be this product's ISSUED units being returned.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("quarantine_returned must be called inside transaction.atomic().")
    quantity = int(quantity)
    assets = list(assets)
    if quantity <= 0 or len(assets) > quantity:
        raise InsufficientStock("Invalid quarantine quantity.")
    if product.issued_quantity < quantity:
        raise InsufficientStock(
            f"Insufficient issued stock for product {product.pk}: "
            f"quarantining {quantity}, issued {product.issued_quantity}."
        )
    if any(
        asset.product_id != product.pk or asset.status != InventoryAsset.Status.ISSUED
        for asset in assets
    ):
        raise InsufficientStock("Only this product's issued units can be quarantined.")
    product.issued_quantity -= quantity
    product.needs_fix_quantity += quantity
    product.save(update_fields=["issued_quantity", "needs_fix_quantity", "updated_at"])
    for asset in assets:
        asset.status = InventoryAsset.Status.MAINTENANCE
        asset.save(update_fields=["status", "updated_at"])


def settle_quarantine(product, *, release=0, damaged=0, lost=0):
    """Settle quarantined quantity-tracked units off the needs-fix shelf at triage.

    `release` goes back to available, `damaged`/`lost` to those buckets; whatever is not
    settled stays on the shelf. Locks the product row. Individual products settle per
    asset through `move_asset_status` instead.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("settle_quarantine must be called inside transaction.atomic().")
    moves = {"available_quantity": int(release), "damaged_quantity": int(damaged), "lost_quantity": int(lost)}
    if any(value < 0 for value in moves.values()):
        raise InsufficientStock("Quarantine settlement quantities cannot be negative.")
    total = sum(moves.values())
    locked = InventoryProduct.objects.select_for_update().get(
        pk=product.pk, makerspace_id=product.makerspace_id,
    )
    if total == 0:
        return locked
    if locked.needs_fix_quantity < total:
        raise InsufficientStock(
            f"Cannot settle {total} quarantined units of product {locked.pk}: only "
            f"{locked.needs_fix_quantity} on the needs-fix shelf."
        )
    locked.needs_fix_quantity -= total
    changed = ["needs_fix_quantity"]
    for field, value in moves.items():
        if value:
            setattr(locked, field, getattr(locked, field) + value)
            changed.append(field)
    locked.save(update_fields=[*changed, "updated_at"])
    return locked


def open_quarantine_lines(product):
    """Report-owned quantity on the shelf, read while holding the product lock."""
    from apps.hardware_requests.models import HardwareRequestItem, PublicProblemReport

    requests = PublicProblemReport.objects.filter(
        makerspace_id=product.makerspace_id, resolved_at__isnull=True,
    ).values("request_id")
    return HardwareRequestItem.objects.filter(
        product=product, request_id__in=requests, needs_fix_quantity__gt=0,
    )


def assert_unallocated_shelf_stock(product, quantity):
    held = open_quarantine_lines(product).aggregate(total=Sum("needs_fix_quantity"))["total"] or 0
    if quantity > product.needs_fix_quantity - held:
        raise InsufficientStock("Triage the open problem reports before moving their units off the shelf.")


def settle_report_quantity(item, report, *, outcome, quantity, actor):
    """Settle the locked request line's own quantity and return its bucket movement."""
    if not connection.in_atomic_block:
        raise RuntimeError("Report quantity settlement requires transaction.atomic().")
    if item.request_id != report.request_id:
        raise InsufficientStock("Quarantine line does not belong to this report.")
    product = InventoryProduct.objects.select_for_update().get(
        pk=item.product_id, makerspace_id=report.makerspace_id,
    )
    if product.tracking_mode != TrackingMode.QUANTITY:
        raise InsufficientStock("Individual quarantine must be settled by its asset rows.")
    before = stock_snapshot(product)
    quarantined = item.needs_fix_quantity
    if quarantined:
        others = open_quarantine_lines(product).exclude(pk=item.pk).aggregate(
            total=Sum("needs_fix_quantity"),
        )["total"] or 0
        if others and product.needs_fix_quantity < quarantined + others:
            raise InsufficientStock(
                "The shelf has fewer units than its open reports hold. Reconcile the shelf before triage."
            )
        # Earlier deployments let staff move goods off the shelf directly. When only
        # one open line claims it, settle just what remains, never healthy stock.
        held = min(quarantined, product.needs_fix_quantity)
        from_shelf = min(quantity, held)
        from_available = 0
        released = held - from_shelf
        product = settle_quarantine(
            product, release=released,
            damaged=from_shelf if outcome == "damaged" else 0,
            lost=from_shelf if outcome == "missing" else 0,
        )
    else:
        from_shelf = released = 0
        from_available = quantity
        if from_available:
            product = move_available_to_triage_bucket(
                product, from_available, outcome=outcome,
                reason=f"Public problem report #{report.pk}: {outcome}", actor=actor,
            )
    return {
        "from_quarantine": from_shelf,
        "from_available": from_available,
        "released_to_available": released,
        "before": before,
        "after": stock_snapshot(product),
    }

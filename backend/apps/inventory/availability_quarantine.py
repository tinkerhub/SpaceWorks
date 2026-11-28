"""Problem-report quarantine: units returned with a reported problem wait on the shelf.

A public self-checkout return that reports a problem must not put the units straight
back into `available` -- another member could check the broken tool out before staff
triage it. The return parks them in `needs_fix` instead (asset rows MAINTENANCE, the
same bucket the to-be-fixed shelf uses), which removes them from self-checkout, and
triage later settles that quarantine into available / damaged / lost or leaves it on
the shelf.
"""

from django.db import connection

from apps.inventory.availability_types import InsufficientStock
from apps.inventory.models import InventoryAsset, InventoryProduct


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
    locked = InventoryProduct.objects.select_for_update().get(pk=product.pk)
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

from django.db import connection

from apps.audit import services as audit
from apps.inventory.availability_quarantine import assert_unallocated_shelf_stock
from apps.inventory.availability_types import InsufficientStock, StaleStockCount
from apps.inventory.models import InventoryProduct, TrackingMode
from apps.inventory.stock_audit import stock_snapshot


def _move(
    product, quantity, *, source, destination, action, expected_source=None,
    expected_needs_fix=None, expected_available=None, actor=None,
):
    if not connection.in_atomic_block:
        raise RuntimeError("Quantity fix actions must be called inside transaction.atomic().")
    locked = InventoryProduct.objects.select_for_update().get(pk=product.pk, makerspace_id=product.makerspace_id)
    if locked.tracking_mode == TrackingMode.INDIVIDUAL:
        raise InsufficientStock(
            "Individual stock is derived from unit assets. Open the inventory item's "
            "individual units to change their status; quantity-based repair, shelve "
            "and scrap actions are unavailable."
        )
    source_count = getattr(locked, source)
    if (
        (expected_source is not None and expected_source != source_count)
        or (expected_needs_fix is not None and expected_needs_fix != locked.needs_fix_quantity)
        or (expected_available is not None and expected_available != locked.available_quantity)
    ):
        raise StaleStockCount("The stock counts changed. Reload the item before trying again.")
    if type(quantity) is not int or quantity <= 0 or source_count < quantity:
        raise InsufficientStock(f"Cannot {action} {quantity}: only {source_count} units in the source bucket.")
    if source == "needs_fix_quantity":
        assert_unallocated_shelf_stock(locked, quantity)

    before = stock_snapshot(locked)
    setattr(locked, source, source_count - quantity)
    if destination == "total_quantity":
        locked.total_quantity -= quantity
    else:
        setattr(locked, destination, getattr(locked, destination) + quantity)
    locked.save(update_fields=[source, destination, "updated_at"])
    if actor is not None:
        audit.record(
            actor, f"inventory.needs_fix_{action}", makerspace=locked.makerspace, target=locked,
            meta={"quantity": quantity, "before": before, "after": stock_snapshot(locked)},
        )
    return locked


def repair_from_needs_fix(
    product, quantity, *, expected_source=None, expected_needs_fix=None,
    expected_available=None, actor=None,
):
    """Move repaired units off the to-be-fixed shelf back into available stock."""
    return _move(
        product, quantity, source="needs_fix_quantity", destination="available_quantity", action="repair",
        expected_source=expected_source, expected_needs_fix=expected_needs_fix,
        expected_available=expected_available, actor=actor,
    )


def move_available_to_needs_fix(
    product, quantity, *, expected_source=None, expected_needs_fix=None,
    expected_available=None, actor=None,
):
    """Move available units out of circulation onto the to-be-fixed shelf."""
    return _move(
        product, quantity, source="available_quantity", destination="needs_fix_quantity", action="shelve",
        expected_source=expected_source, expected_needs_fix=expected_needs_fix,
        expected_available=expected_available, actor=actor,
    )


def scrap_from_needs_fix(
    product, quantity, *, expected_source=None, expected_needs_fix=None,
    expected_available=None, actor=None,
):
    """Remove unrepairable units from the to-be-fixed shelf and from inventory (total drops)."""
    return _move(
        product, quantity, source="needs_fix_quantity", destination="total_quantity", action="scrap",
        expected_source=expected_source, expected_needs_fix=expected_needs_fix,
        expected_available=expected_available, actor=actor,
    )

"""Manual counts are for quantity products; unit-backed workflows keep their primitive."""
from django.db import transaction

from apps.inventory.availability_quantities import adjust_quantities
from apps.inventory.availability_types import InsufficientStock, StaleStockCount
from apps.inventory.models import InventoryProduct, TrackingMode


@transaction.atomic
def adjust_manual_quantities(product, *, expected=None, **kwargs):
    """`expected` maps bucket field -> the count the caller computed its deltas from.

    A console "Set available 5" becomes a delta from the count on screen; if that count
    is stale (another desk issued or adjusted meanwhile) or the same submit arrives
    twice, applying the delta again would land on the wrong number. Compared under the
    row lock, so a mismatch refuses with nothing written.
    """
    locked = InventoryProduct.objects.select_for_update().get(pk=product.pk)
    if locked.tracking_mode == TrackingMode.INDIVIDUAL:
        raise InsufficientStock(
            "Individual stock is derived from unit assets. Verify physical units and use QR Tools "
            "to generate units or update their status; manual quantity adjustments are unavailable."
        )
    for field, count in (expected or {}).items():
        current = getattr(locked, field)
        if current != count:
            label = field.removesuffix("_quantity").replace("_", " ")
            raise StaleStockCount(
                f"{locked.name} now has {current} {label}, not {count}: the counts changed "
                "since you opened them. Reload the item and enter the adjustment again."
            )
    return adjust_quantities(locked, **kwargs)

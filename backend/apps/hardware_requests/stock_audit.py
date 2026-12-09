"""Read product buckets for request workflow audit events."""

from apps.inventory.models import InventoryProduct

_FIELDS = (
    "total_quantity", "available_quantity", "reserved_quantity", "issued_quantity",
    "damaged_quantity", "lost_quantity", "needs_fix_quantity",
)


def product_snapshot(makerspace_id, product_ids, *, lock=False):
    products = InventoryProduct.objects.filter(
        makerspace_id=makerspace_id, pk__in=product_ids,
    ).order_by("pk")
    if lock:
        products = products.select_for_update()
    return {
        row["id"]: {field: row[field] for field in _FIELDS}
        for row in products.values("id", *_FIELDS)
    }


def product_changes(makerspace_id, before, *, include_unchanged=False):
    after = product_snapshot(makerspace_id, before)
    return [
        {"product_id": pk, "before": buckets, "after": after[pk]}
        for pk, buckets in before.items() if include_unchanged or buckets != after[pk]
    ]

from rest_framework.exceptions import ValidationError

from apps.procurement.models import ToBuyItem
from apps.procurement.receipt_replay import inventory_outstanding_quantity, keyed_inventory_receipts

Status = ToBuyItem.Status
NEXT_STATUSES = {
    Status.REQUESTED: {Status.APPROVED, Status.CANCELLED},
    Status.APPROVED: {Status.ORDERED, Status.CANCELLED},
    Status.ORDERED: {Status.RECEIVED, Status.CANCELLED},
}


def purchase_snapshot(item):
    return {
        "status": item.status,
        "quantity": item.quantity,
        "inventory_received_quantity": item.inventory_received_quantity,
        "estimated_unit_cost": str(item.estimated_unit_cost) if item.estimated_unit_cost is not None else None,
        "actual_unit_cost": str(item.actual_unit_cost) if item.actual_unit_cost is not None else None,
        "purchaser_id": item.purchaser_id,
    }


def validate_purchase_change(item, data):
    if item is None:
        if data.get("status", Status.REQUESTED) != Status.REQUESTED:
            raise ValidationError({"status": "Start a new purchase in the requested state."})
        return
    next_status = data.get("status", item.status)
    if next_status != item.status and next_status not in NEXT_STATUSES.get(item.status, ()):
        raise ValidationError({"status": f"Cannot change a {item.status} purchase to {next_status}."})
    if item.inventory_received_quantity or item.moved_to_inventory_at:
        for field in ("quantity", "estimated_unit_cost", "actual_unit_cost"):
            if field in data and data[field] != getattr(item, field):
                raise ValidationError({field: "Cannot amend quantities or costs after posting stock."})


def retains_purchase_history(item):
    return (
        item.status == Status.RECEIVED
        or bool(item.inventory_received_quantity)
        or item.moved_to_inventory_at is not None
    )


def validate_purchase_deletion(item):
    if retains_purchase_history(item):
        raise ValidationError({"status": "Received purchases must be retained."})


def has_keyed_inventory_receipt(item):
    if not item.inventory_received_quantity:
        return False
    return keyed_inventory_receipts(item.makerspace_id, str(item.pk)).exists()


def inventory_receipt_balance(item, quantity, *, key, topup, product_id):
    pending = inventory_outstanding_quantity(item)
    if not pending and (item.moved_to_inventory_at or item.inventory_received_quantity):
        raise ValidationError({"detail": "Already moved to inventory."})
    if item.inventory_received_quantity:
        if key is None:
            raise ValidationError({"idempotency_key": "Required when posting a subsequent delivery."})
        if not topup or product_id != item.resulting_product_id:
            raise ValidationError({"product_id": "Use the same inventory item as the first delivery."})
    if key is None:
        # 1.0.0 posted the amount supplied by the operator as a single, final receipt.
        return pending, 0
    if quantity > pending:
        raise ValidationError({"quantity": f"Only {pending} units are outstanding."})
    return pending, pending - quantity

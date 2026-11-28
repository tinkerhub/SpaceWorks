"""Individual units on a direct loan: settle departed units, flip returned ones.

A direct loan must resolve every outstanding unit at once, and only units still ISSUED
can be resolved by the return form. If staff moved a loaned unit out of ISSUED while it
was out (shelved, damaged, lost or retired through the inventory screens), the request
line still counted it outstanding, so the loan could never be returned. Those moves
already went through `availability.move_asset_status`, which moved the product buckets;
the return only records the unit on the request line, by where it went, without
touching stock again.
"""

from apps.audit import services as audit
from apps.hardware_requests.return_helpers import (
    OUTCOME_MAP,
    audit_asset_return,
    remaining_quantity,
)
from apps.hardware_requests.workflow_errors import ReturnValidationError
from apps.inventory.models import InventoryAsset, TrackingMode

Status = InventoryAsset.Status
# Item counter a departed unit is recorded under, by the status staff moved it to.
DEPARTED_COUNTERS = {
    Status.AVAILABLE: "returned_quantity",
    Status.RESERVED: "returned_quantity",
    Status.MAINTENANCE: "returned_quantity",
    Status.DAMAGED: "damaged_quantity",
    Status.RETIRED: "damaged_quantity",
    Status.LOST: "missing_quantity",
}


def departed_units(loan, items, assets):
    """Map item pk -> loan units no longer ISSUED that still count as outstanding.

    `items` are the loan's request lines, `assets` the loan's unit rows (any status).
    Shared by the return (locked rows) and the serializer (plain reads).
    """
    pending = {}
    for asset in sorted(assets, key=lambda row: row.pk):
        if asset.status != Status.ISSUED:
            pending.setdefault(asset.product_id, []).append(asset)
    issued = {}
    for asset in assets:
        if asset.status == Status.ISSUED:
            issued[asset.product_id] = issued.get(asset.product_id, 0) + 1
    result = {}
    for item in sorted(items, key=lambda line: (line.product_id, line.pk)):
        if item.product.tracking_mode != TrackingMode.INDIVIDUAL:
            continue
        returnable = min(remaining_quantity(item), issued.get(item.product_id, 0))
        issued[item.product_id] = issued.get(item.product_id, 0) - returnable
        gap = remaining_quantity(item) - returnable
        candidates = pending.get(item.product_id, [])
        if gap > 0 and candidates:
            result[item.pk] = candidates[:gap]
            del candidates[:gap]
    return result


def settle_departed_units(actor, loan):
    """Record departed units on their request lines (caller holds the loan lock)."""
    asset_ids = [int(asset_id) for asset_id in (loan.asset_ids or [])]
    if not asset_ids:
        return
    items = list(
        loan.request.items.select_for_update(of=("self",))
        .select_related("product")
        .order_by("pk")
    )
    assets = list(
        InventoryAsset.objects.select_for_update()
        .filter(pk__in=asset_ids, makerspace=loan.makerspace)
        .order_by("pk")
    )
    by_pk = {item.pk: item for item in items}
    for item_pk, units in departed_units(loan, items, assets).items():
        item = by_pk[item_pk]
        fields = set()
        for asset in units:
            counter = DEPARTED_COUNTERS.get(asset.status, "missing_quantity")
            setattr(item, counter, getattr(item, counter) + 1)
            fields.add(counter)
            audit.record(
                actor,
                "asset.settled_at_return",
                makerspace=loan.makerspace,
                target=asset,
                meta={
                    "request_id": loan.request_id,
                    "request_item_id": item.pk,
                    "loan_id": loan.pk,
                    "status": asset.status,
                    "recorded_as": counter,
                },
            )
        item.save(update_fields=sorted(fields))


def flip_direct_loan_assets(actor, locked, item, resolution, event):
    asset_ids = [int(asset_id) for asset_id in (locked.asset_ids or [])]
    assets = list(
        InventoryAsset.objects.select_for_update()
        .filter(
            pk__in=asset_ids,
            product=item.product,
            makerspace=locked.makerspace,
            status=Status.ISSUED,
        )
        .order_by("pk")
    )
    assets_by_id = {asset.pk: asset for asset in assets}
    asset_outcomes = resolution["asset_outcomes"]
    if asset_outcomes:
        requested_ids = [asset["asset_id"] for asset in asset_outcomes]
        if len(set(requested_ids)) != len(requested_ids) or any(
            asset_id not in assets_by_id for asset_id in requested_ids
        ):
            raise ReturnValidationError(
                "Return asset does not belong to this direct loan."
            )
        flipped = [
            (assets_by_id[outcome["asset_id"]], OUTCOME_MAP[outcome["outcome"]][1])
            for outcome in asset_outcomes
        ]
    else:
        quantity = resolution["returned"]
        if quantity <= 0:
            return
        if len(assets) < quantity:
            raise ReturnValidationError("Return quantity exceeds issued direct loan assets.")
        flipped = [(asset, Status.AVAILABLE) for asset in assets[:quantity]]
    for asset, status in flipped:
        asset.status = status
        asset.save(update_fields=["status", "updated_at"])
        audit_asset_return(actor, locked.request, item, asset, event, None)

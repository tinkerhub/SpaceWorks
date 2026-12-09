"""Individual units on a direct loan: settle departed units, flip returned ones.

Only units still ISSUED can be resolved by the return form. If staff moved a unit out
of ISSUED while it was on loan, the request line still counts it as outstanding. Those moves
already went through `availability.move_asset_status`, which moved the product buckets;
the return only records the unit on the request line, by where it went, without
touching stock again.
"""

from apps.audit import services as audit
from apps.boxes.models import QrCode, QrScanEvent
from apps.hardware_requests.asset_link_models import HardwareRequestItemAsset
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


def settle_departed_units(actor, loan, event):
    """Record departed units on their request lines (caller holds the loan lock)."""
    asset_ids = outstanding_asset_ids(loan)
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
            _settle_asset_link(item, asset, _COUNTER_OUTCOMES[counter], event)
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
    asset_ids = outstanding_asset_ids(locked)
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
            (assets_by_id[outcome["asset_id"]], *OUTCOME_MAP[outcome["outcome"]])
            for outcome in asset_outcomes
        ]
    else:
        quantity = resolution["returned"]
        if quantity <= 0:
            return
        if len(assets) < quantity:
            raise ReturnValidationError("Return quantity exceeds issued direct loan assets.")
        flipped = [(asset, HardwareRequestItemAsset.Outcome.RETURNED, Status.AVAILABLE) for asset in assets[:quantity]]
    for asset, outcome, status in flipped:
        asset.status = status
        asset.save(update_fields=["status", "updated_at"])
        _settle_asset_link(item, asset, outcome, event)
        audit_asset_return(actor, locked.request, item, asset, event, None)


_COUNTER_OUTCOMES = {
    "returned_quantity": HardwareRequestItemAsset.Outcome.RETURNED,
    "damaged_quantity": HardwareRequestItemAsset.Outcome.DAMAGED,
    "missing_quantity": HardwareRequestItemAsset.Outcome.LOST,
}


def _settle_asset_link(item, asset, outcome, event):
    HardwareRequestItemAsset.objects.filter(
        request_item=item, asset=asset, outcome=HardwareRequestItemAsset.Outcome.ISSUED,
    ).update(outcome=outcome, return_event=event, returned_at=event.created_at)


def link_issued_assets(request, asset_ids):
    if not asset_ids:
        return
    items = dict(request.items.values_list("product_id", "pk"))
    assets = InventoryAsset.objects.filter(makerspace_id=request.makerspace_id, pk__in=asset_ids)
    HardwareRequestItemAsset.objects.bulk_create(
        HardwareRequestItemAsset(request_item_id=items[asset.product_id], asset=asset)
        for asset in assets
    )


def outstanding_asset_ids(loan):
    asset_ids = [int(asset_id) for asset_id in (loan.asset_ids or [])]
    if not asset_ids:
        return []
    outcomes = dict(HardwareRequestItemAsset.objects.filter(
        request_item__request_id=loan.request_id,
    ).values_list("asset_id", "outcome"))
    if not outcomes:
        return asset_ids
    return [
        asset_id for asset_id in asset_ids
        if outcomes.get(asset_id) == HardwareRequestItemAsset.Outcome.ISSUED
    ]


def supports_partial_return(loan):
    if not loan.asset_ids:
        return True
    return set(HardwareRequestItemAsset.objects.filter(
        request_item__request_id=loan.request_id, outcome=HardwareRequestItemAsset.Outcome.ISSUED,
    ).values_list("asset_id", flat=True)) == {int(asset_id) for asset_id in loan.asset_ids}


def release_settled_holds(loan):
    """Keep the legacy outstanding-unit and QR holds current on an open loan."""
    remaining = set(outstanding_asset_ids(loan))
    settled = {int(asset_id) for asset_id in loan.asset_ids} - remaining
    if not settled:
        return
    # Use the issued target snapshot. A label's current target is not history.
    released_labels = set(QrScanEvent.objects.filter(
        request_id=loan.request_id, makerspace_id=loan.makerspace_id,
        context=QrScanEvent.Context.ISSUE, target_type_at_scan=QrCode.TargetType.ASSET,
        target_id_at_scan__in=settled,
    ).values_list("qr_code_id", flat=True))
    loan.asset_ids = [asset_id for asset_id in loan.asset_ids if int(asset_id) in remaining]
    loan.qr_ids = [qr_id for qr_id in loan.qr_ids if int(qr_id) not in released_labels]
    if loan.qr_code_id in released_labels:
        loan.qr_code_id = next(iter(loan.qr_ids), None)
    loan.save(update_fields=["asset_ids", "qr_ids", "qr_code"])

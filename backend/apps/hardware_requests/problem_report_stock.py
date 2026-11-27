"""Stock settlement for problem-report triage.

New reports quarantine every returned unit on the needs-fix shelf (request line
`needs_fix_quantity`, asset rows MAINTENANCE; see `availability_quarantine`). Reports
filed before that change put the units straight back into available. Triage settles
both: the triaged quantity comes off the shelf first and only falls back to available
for whatever is not (or no longer) quarantined, and quarantined units the outcome does
not keep are released back to available.
"""

from apps.hardware_requests.models import PublicProblemReport
from apps.hardware_requests.workflow_errors import ReturnValidationError
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode

Outcome = PublicProblemReport.Outcome
ASSET_STATUS_OUTCOMES = {
    Outcome.DAMAGED: InventoryAsset.Status.DAMAGED,
    Outcome.MISSING: InventoryAsset.Status.LOST,
    Outcome.NEEDS_FIX: InventoryAsset.Status.MAINTENANCE,
}
_QUARANTINE_SETTLEMENT = {Outcome.DAMAGED: "damaged", Outcome.MISSING: "lost"}


def settle_report_stock(actor, report, outcome, items, triaged):
    """Move stock for every line of the report's request; returns audit movements.

    `items` are the request's locked lines, `triaged` maps item pk -> triaged quantity
    (empty for no_issue). Locks: all loan assets first, then products in pk order.
    """
    assets = _locked_loan_assets(report)
    movements = []
    for item in sorted(items, key=lambda line: (line.product_id, line.pk)):
        quantity = triaged.get(item.pk, 0)
        quarantined = item.needs_fix_quantity
        if not quantity and not quarantined:
            continue
        if item.product.tracking_mode == TrackingMode.INDIVIDUAL:
            from_shelf, from_available, released = _settle_assets(item, outcome, quantity, quarantined, assets)
        else:
            from_shelf, from_available, released = _settle_quantity(
                actor, report, item, outcome, quantity, quarantined
            )
        _update_line(item, outcome, quantity)
        movements.append(
            {
                "item_id": item.pk,
                "product_id": item.product_id,
                "triaged": quantity,
                "from_quarantine": from_shelf,
                "from_available": from_available,
                "released_to_available": released,
            }
        )
    return movements


def _locked_loan_assets(report):
    asset_ids = [int(asset_id) for asset_id in (report.loan.asset_ids or [])]
    if not asset_ids:
        return []
    return list(
        InventoryAsset.objects.select_for_update()
        .filter(
            pk__in=asset_ids,
            makerspace=report.makerspace,
            status__in=[InventoryAsset.Status.MAINTENANCE, InventoryAsset.Status.AVAILABLE],
        )
        .order_by("pk")
    )


def _settle_quantity(actor, report, item, outcome, quantity, quarantined):
    product = InventoryProduct.objects.select_for_update().get(pk=item.product_id)
    # Staff may already have repaired or scrapped shelf units; never settle more than is there.
    held = min(quarantined, product.needs_fix_quantity)
    from_shelf = min(quantity, held)
    # A quarantined report's units were on the shelf; any staff already moved off it are
    # settled. Only a legacy report (returned straight to available) debits available --
    # otherwise one broken tool would also take a healthy unit with it.
    from_available = 0 if quarantined else quantity - from_shelf
    released = held - from_shelf
    bucket = _QUARANTINE_SETTLEMENT.get(outcome)
    settlement = {"release": released}
    if bucket:
        settlement[bucket] = from_shelf
    availability.settle_quarantine(product, **settlement)
    if from_available:
        availability.move_available_to_triage_bucket(
            product,
            from_available,
            outcome=outcome,
            reason=f"Public problem report #{report.pk}: {outcome}",
            actor=actor,
        )
    return from_shelf, from_available, released


def _settle_assets(item, outcome, quantity, quarantined, assets):
    product_assets = [asset for asset in assets if asset.product_id == item.product_id]
    on_shelf = [a for a in product_assets if a.status == InventoryAsset.Status.MAINTENANCE][:quarantined]
    # As for quantity items: a quarantined report settles only what is still on the
    # shelf. A unit staff already repaired back to available is healthy stock now, and
    # marking it damaged/lost would take a working tool out with the broken one. Only a
    # legacy report (returned straight to available) picks from the available units.
    back_in_stock = (
        [] if quarantined
        else [a for a in product_assets if a.status == InventoryAsset.Status.AVAILABLE]
    )
    chosen = (on_shelf + back_in_stock)[:quantity]
    # A quarantined unit staff already retired or lent out again has left this report's
    # hands; the line still records the outcome. Only a legacy report must find them all.
    if len(chosen) != quantity and not quarantined:
        raise ReturnValidationError("Triage quantity exceeds returned assets for this item.")
    target = ASSET_STATUS_OUTCOMES.get(outcome)
    for asset in chosen:
        availability.move_asset_status(asset, target)
    released = [asset for asset in on_shelf if asset not in chosen]
    for asset in released:
        availability.move_asset_status(asset, InventoryAsset.Status.AVAILABLE)
    from_shelf = sum(1 for asset in chosen if asset in on_shelf)
    return from_shelf, len(chosen) - from_shelf, len(released)


def _update_line(item, outcome, quantity):
    """Record the triage outcome on the request line, keeping the counters summing to issued."""
    fields = ["needs_fix_quantity"]
    item.needs_fix_quantity = quantity if outcome == Outcome.NEEDS_FIX else 0
    if quantity and outcome in (Outcome.DAMAGED, Outcome.MISSING):
        moved = min(quantity, item.returned_quantity)
        item.returned_quantity -= moved
        if outcome == Outcome.DAMAGED:
            item.damaged_quantity += moved
            fields.append("damaged_quantity")
        else:
            item.missing_quantity += moved
            fields.append("missing_quantity")
        fields.append("returned_quantity")
    item.save(update_fields=fields)

from apps.audit import services as audit
from apps.boxes.models import QrCode, QrScanEvent
from apps.hardware_requests.models import HardwareRequestItemAsset
from apps.hardware_requests.workflow_errors import InvalidTransition, RequestValidationError
from apps.inventory.availability import REJECT_NEEDS_FIX
from apps.inventory.models import InventoryAsset, TrackingMode


INDIVIDUAL_HANDOUT_ERROR = (
    "Individual-tracked products require scanned asset QR codes for handout."
)
REJECT_UNIT_ERROR = (
    "A unit rejected as broken must be an available unit of an individually "
    "tracked item on this request."
)


def split_broken_rejects(rejects):
    """Split issue `rejects` into quantity rejects and per-unit rejects.

    [{"item_id", "broken", "disposition"}] rejects a count of a quantity-tracked line;
    [{"asset_qr_payload", "disposition"}] rejects one specific individual unit. Either
    goes to the needs-fix shelf ("needs_fix") or out of service ("remove").
    """
    rejects_by_item, asset_rejects = {}, []
    for entry in rejects or []:
        disposition = entry.get("disposition", REJECT_NEEDS_FIX)
        payload = str(entry.get("asset_qr_payload") or "").strip()
        if payload:
            asset_rejects.append((payload, disposition))
        elif int(entry.get("broken", 0)) > 0:
            item_id = int(entry["item_id"])
            if item_id in rejects_by_item:
                raise RequestValidationError("Duplicate item in broken rejects.")
            rejects_by_item[item_id] = (int(entry["broken"]), disposition)
    return rejects_by_item, asset_rejects


def validate_issue_quantities(locked, issue_quantities, short_reason, rejects_by_item, rejected_assets):
    """Validate the final handover against locked approval lines and broken units."""
    items = {item.pk: item for item in locked.items.select_related("product").order_by("pk")}
    if issue_quantities.keys() - items.keys():
        raise RequestValidationError("Unknown item in issue_quantities.")
    if rejects_by_item.keys() - items.keys():
        raise RequestValidationError("Unknown item in broken rejects.")

    lines = []
    for item_id, item in items.items():
        counted_broken = rejects_by_item.get(item_id, (0, None))[0]
        if counted_broken and item.product.tracking_mode == TrackingMode.INDIVIDUAL:
            raise RequestValidationError(
                "Individual-tracked items are rejected per unit: scan the broken "
                "unit's QR and mark it broken instead of entering a count."
            )
        broken = counted_broken + len(rejected_assets.get(item_id, ()))
        accepted = item.accepted_quantity
        if broken > accepted:
            raise RequestValidationError("Cannot reject more units as broken than were accepted.")
        issued = issue_quantities.get(item_id, accepted - broken)
        if type(issued) is not int or not 0 <= issued <= accepted - broken:
            raise RequestValidationError(
                f"Issue quantity for item {item_id} must be between 0 and {accepted - broken}."
            )
        lines.append({
            "item_id": item_id, "product_id": item.product_id, "accepted": accepted,
            "issued": issued, "broken": broken, "released": accepted - broken - issued,
        })

    # An "issue" that hands over nothing would leave an ISSUED request with no unit
    # outstanding, which no return can ever close.
    if not any(line["issued"] for line in lines):
        raise RequestValidationError("Nothing would be issued. Cancel the accepted request instead.")
    if any(line["released"] for line in lines) and (
        not isinstance(short_reason, str) or not 1 <= len(short_reason.strip()) <= 500
    ):
        raise RequestValidationError("A short handover requires a reason of 1 to 500 characters.")
    return lines


def issue_individual_assets(actor, locked, asset_qr_payloads, asset_rejects, issue_quantities):
    """Flip scanned units to ISSUED; resolve broken-unit rejects for the same lines.

    Scan each individual unit issued, or (via `asset_rejects`, [(payload, disposition)])
    rejected as broken. Released units stay available and require no scan. Returns
    {item_id: [(asset, disposition, qr)]} for the rejected units, which
    `availability.issue_items` takes off the reservation. Locks QR -> asset.
    """
    individual_items = list(
        locked.items.select_related("product")
        .filter(product__tracking_mode=TrackingMode.INDIVIDUAL, accepted_quantity__gt=0)
        .order_by("product_id", "pk")
    )
    reject_payloads = [payload for payload, _disposition in asset_rejects]
    if not individual_items:
        if reject_payloads:
            raise RequestValidationError(REJECT_UNIT_ERROR)
        if asset_qr_payloads:
            raise RequestValidationError(INDIVIDUAL_HANDOUT_ERROR)
        return {}

    qrs = _locked_unique_qrs(locked, [*asset_qr_payloads, *reject_payloads])
    assets_by_id = {
        asset.pk: asset
        for asset in InventoryAsset.objects.select_for_update()
        .filter(
            pk__in=[qr.target_id for qr in qrs],
            makerspace=locked.makerspace,
            status=InventoryAsset.Status.AVAILABLE,
        )
        .order_by("pk")
    }
    assets_by_product = {}
    rejected_by_product = {}
    qr_by_asset_id = {}
    for index, qr in enumerate(qrs):
        asset = assets_by_id.get(qr.target_id)
        rejected = index >= len(asset_qr_payloads)
        if asset is None:
            raise RequestValidationError(REJECT_UNIT_ERROR if rejected else INDIVIDUAL_HANDOUT_ERROR)
        if rejected:
            disposition = asset_rejects[index - len(asset_qr_payloads)][1]
            rejected_by_product.setdefault(asset.product_id, []).append((asset, disposition, qr))
        else:
            assets_by_product.setdefault(asset.product_id, []).append(asset)
        qr_by_asset_id[asset.pk] = qr

    rejected_by_item = {}
    for item in individual_items:
        pending_rejects = rejected_by_product.get(item.product_id, [])
        explicit_count = issue_quantities.get(item.pk)
        if explicit_count is not None and (
            type(explicit_count) is not int or not 0 <= explicit_count <= item.accepted_quantity
        ):
            raise RequestValidationError(f"Invalid issue quantity for item {item.pk}.")
        reject_capacity = item.accepted_quantity - (explicit_count or 0)
        item_rejects = pending_rejects[:reject_capacity]
        del pending_rejects[:reject_capacity]
        if item_rejects:
            rejected_by_item[item.pk] = item_rejects
        issue_count = (
            explicit_count if explicit_count is not None else item.accepted_quantity - len(item_rejects)
        )
        assets = assets_by_product.get(item.product_id, [])
        if len(assets) < issue_count:
            raise RequestValidationError(INDIVIDUAL_HANDOUT_ERROR)
        item_assets = sorted(assets[:issue_count], key=lambda asset: asset.pk)
        del assets[:issue_count]
        for asset in item_assets:
            _issue_asset(actor, locked, item, asset, qr_by_asset_id[asset.pk])

    if any(assets_by_product.values()):
        raise RequestValidationError(INDIVIDUAL_HANDOUT_ERROR)
    if any(rejected_by_product.values()):
        raise RequestValidationError(REJECT_UNIT_ERROR)
    return rejected_by_item


def _locked_unique_qrs(locked, payloads):
    qrs_by_payload = {
        qr.payload: qr
        for qr in QrCode.objects.select_for_update()
        .filter(
            makerspace=locked.makerspace,
            payload__in=payloads,
            status=QrCode.Status.ACTIVE,
            target_type=QrCode.TargetType.ASSET,
        )
        .order_by("pk")
    }
    seen_qr_ids = set()
    qrs = []
    for payload in payloads:
        qr = qrs_by_payload.get(payload)
        if qr is None:
            raise RequestValidationError(INDIVIDUAL_HANDOUT_ERROR)
        if qr.id in seen_qr_ids:
            raise InvalidTransition("The same QR code was scanned more than once.")
        seen_qr_ids.add(qr.id)
        qrs.append(qr)
    return qrs


def _issue_asset(actor, locked, item, asset, qr):
    asset.status = InventoryAsset.Status.ISSUED
    asset.save(update_fields=["status", "updated_at"])
    HardwareRequestItemAsset.objects.create(
        request_item=item,
        asset=asset,
        outcome=HardwareRequestItemAsset.Outcome.ISSUED,
    )
    QrScanEvent.objects.create(
        makerspace=locked.makerspace,
        qr_code=qr,
        request=locked,
        actor=actor,
        context=QrScanEvent.Context.ISSUE,
    )
    audit.record(
        actor,
        "asset.issued",
        makerspace=locked.makerspace,
        target=asset,
        meta={
            "request_id": locked.pk,
            "request_item_id": item.pk,
            "qr_id": qr.pk,
        },
    )


def audit_broken_rejects(actor, locked, rejects_by_item, rejected_by_item):
    """One audit entry per unit rejected as broken; returns the `request.issued` summary.

    Runs after `availability.issue_items`, so a rejected asset already carries the
    status its disposition sent it to.
    """
    items = {item.pk: item for item in locked.items.all()}
    summary = []
    for item_id, (broken, disposition) in sorted(rejects_by_item.items()):
        item = items[item_id]
        audit.record(
            actor,
            "request.item_rejected_at_handover",
            makerspace=locked.makerspace,
            target=item,
            meta={
                "request_id": locked.pk,
                "product_id": item.product_id,
                "quantity": broken,
                "disposition": disposition,
            },
        )
        summary.append(
            {"item_id": item_id, "product_id": item.product_id, "quantity": broken, "disposition": disposition}
        )
    for item_id, rejects in sorted(rejected_by_item.items()):
        for asset, disposition, qr in rejects:
            audit.record(
                actor,
                "asset.rejected_at_handover",
                makerspace=locked.makerspace,
                target=asset,
                meta={
                    "request_id": locked.pk,
                    "request_item_id": item_id,
                    "product_id": asset.product_id,
                    "qr_id": qr.pk,
                    "disposition": disposition,
                    "status": asset.status,
                },
            )
            summary.append(
                {
                    "item_id": item_id,
                    "product_id": asset.product_id,
                    "asset_id": asset.pk,
                    "quantity": 1,
                    "disposition": disposition,
                }
            )
    return summary

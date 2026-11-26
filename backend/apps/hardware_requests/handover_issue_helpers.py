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
            rejects_by_item[int(entry["item_id"])] = (int(entry["broken"]), disposition)
    return rejects_by_item, asset_rejects


def validate_broken_rejects(locked, rejects_by_item, rejected_assets_by_item=None):
    """Quantity rejects name an item and a count; an individual-tracked item rejects the
    specific broken unit by its QR instead (see `issue_individual_assets`), so the asset
    row and the product buckets move together."""
    rejected_assets_by_item = rejected_assets_by_item or {}
    items = {item.id: item for item in locked.items.select_related("product")}
    for item_id, (broken, _disposition) in rejects_by_item.items():
        item = items.get(item_id)
        if item is None:
            raise RequestValidationError("Unknown item in broken rejects.")
        if broken > item.accepted_quantity:
            raise RequestValidationError(
                "Cannot reject more units as broken than were accepted."
            )
        if item.product.tracking_mode == TrackingMode.INDIVIDUAL:
            raise RequestValidationError(
                "Individual-tracked items are rejected per unit: scan the broken "
                "unit's QR and mark it broken instead of entering a count."
            )
    # An "issue" that hands over nothing would leave an ISSUED request with no unit
    # outstanding, which no return can ever close.
    issued_total = sum(
        item.accepted_quantity
        - rejects_by_item.get(item.id, (0, None))[0]
        - len(rejected_assets_by_item.get(item.id, ()))
        for item in items.values()
    )
    if issued_total <= 0:
        raise RequestValidationError(
            "Every accepted unit was rejected as broken, so nothing would be issued."
        )


def issue_individual_assets(actor, locked, asset_qr_payloads, asset_rejects=()):
    """Flip scanned units to ISSUED; resolve broken-unit rejects for the same lines.

    Every accepted individual unit is scanned exactly once: to issue it, or (via
    `asset_rejects`, [(payload, disposition)]) to reject it as broken. Returns
    {item_id: [(asset, disposition, qr)]} for the rejected units, which
    `availability.issue_items` takes off the reservation. Locks QR -> asset.
    """
    individual_items = list(
        locked.items.select_related("product")
        .filter(product__tracking_mode=TrackingMode.INDIVIDUAL, accepted_quantity__gt=0)
        .order_by("product_id", "pk")
    )
    reject_payloads = [payload for payload, _disposition in asset_rejects]
    expected_count = sum(item.accepted_quantity for item in individual_items)
    if expected_count == 0:
        if reject_payloads:
            raise RequestValidationError(REJECT_UNIT_ERROR)
        return {}
    if len(asset_qr_payloads) + len(reject_payloads) != expected_count:
        raise RequestValidationError(INDIVIDUAL_HANDOUT_ERROR)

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
        item_rejects = pending_rejects[: item.accepted_quantity]
        del pending_rejects[: item.accepted_quantity]
        if item_rejects:
            rejected_by_item[item.pk] = item_rejects
        issue_count = item.accepted_quantity - len(item_rejects)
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

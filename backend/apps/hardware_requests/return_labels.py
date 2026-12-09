from apps.boxes.models import CaptureSource, QrCode, QrScanEvent
from apps.hardware_requests.models import HardwareRequestItemAsset
from apps.hardware_requests.workflow_errors import ReturnValidationError
from apps.inventory.models import InventoryAsset


def lock_reviewed_return_assets(locked, resolutions):
    item_ids = [row["item"].pk for row in resolutions]
    outstanding = HardwareRequestItemAsset.objects.filter(
        request_item_id__in=item_ids, outcome=HardwareRequestItemAsset.Outcome.ISSUED,
    ).values("asset_id")
    list(InventoryAsset.objects.select_for_update().filter(
        makerspace_id=locked.makerspace_id, pk__in=outstanding,
    ).order_by("pk").values_list("pk", flat=True))


def lock_reviewed_return_labels(locked, resolutions):
    outcomes = [asset for row in resolutions for asset in row["asset_outcomes"]]
    payloads = {asset["qr_payload"] for asset in outcomes if "qr_payload" in asset}
    labels = {
        qr.payload: qr for qr in QrCode.objects.select_for_update().filter(
            makerspace_id=locked.makerspace_id, target_type=QrCode.TargetType.ASSET,
            payload__in=payloads,
        ).order_by("pk")
    }
    for asset in outcomes:
        source = asset.get("capture_source", CaptureSource.LIST)
        payload = asset.get("qr_payload")
        if source == CaptureSource.LIST and not payload:
            continue
        qr = labels.get(payload)
        if (
            source not in (CaptureSource.CAMERA, CaptureSource.MANUAL)
            or asset["outcome"] == "missing"
            or qr is None or qr.target_id != asset["asset_id"]
            or (
                qr.status != QrCode.Status.ACTIVE
                and not QrScanEvent.objects.filter(
                    qr_code=qr, request=locked, context=QrScanEvent.Context.ISSUE,
                    target_type_at_scan=QrCode.TargetType.ASSET, target_id_at_scan=asset["asset_id"],
                ).exists()
            )
        ):
            raise ReturnValidationError("Asset QR does not match a physically returned unit.")
    return labels

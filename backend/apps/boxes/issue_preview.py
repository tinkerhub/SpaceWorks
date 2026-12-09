from django.shortcuts import get_object_or_404

from apps.accounts import rbac
from apps.boxes.models import QrCode
from apps.boxes.qr_admission import require_qr_request_scope
from apps.boxes.serializers import QrCodeSerializer
from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset, TrackingMode
from apps.makerspaces.guards import require_module


def preview_issue_asset(request, request_id, payload):
    scoped = rbac.scope_by_action(request.user, rbac.Action.ISSUE_REQUEST, HardwareRequest.objects.select_related("makerspace"))
    loan_request = get_object_or_404(scoped, pk=request_id, status=HardwareRequest.Status.ACCEPTED)
    require_qr_request_scope(request, [loan_request.makerspace_id])
    require_module(loan_request.makerspace, "staff_admin")
    require_module(loan_request.makerspace, "request_workflow")
    qr = get_object_or_404(
        QrCode, makerspace_id=loan_request.makerspace_id, payload=payload,
        status=QrCode.Status.ACTIVE, target_type=QrCode.TargetType.ASSET,
    )
    products = loan_request.items.filter(
        accepted_quantity__gt=0, product__tracking_mode=TrackingMode.INDIVIDUAL,
    ).values("product_id")
    asset = get_object_or_404(
        InventoryAsset.objects.select_related("product"),
        pk=qr.target_id, makerspace_id=loan_request.makerspace_id,
        status=InventoryAsset.Status.AVAILABLE, product_id__in=products,
    )
    return {
        "qr": QrCodeSerializer(qr).data,
        "target": {
            "type": "asset", "product_id": asset.product_id,
            "product": asset.product.name, "asset_tag": asset.asset_tag,
        },
        "allowed_actions": [],
    }

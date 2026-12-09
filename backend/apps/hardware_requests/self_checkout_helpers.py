from collections import Counter

from django.utils import timezone

from apps.boxes.contents import box_requires_separate_contents
from apps.boxes.models import Box, QrCode
from apps.hardware_requests.box_holding import holding_requests
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem, PublicToolLoan
from apps.hardware_requests.workflow_errors import InvalidTransition, RequestValidationError
from apps.inventory import availability
from apps.inventory.stock_audit import stock_snapshot
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode


def _locked_qr(makerspace, payload):
    qr = (
        QrCode.objects.select_for_update()
        .filter(payload=payload, makerspace=makerspace, status=QrCode.Status.ACTIVE)
        .first()
    )
    if qr is None:
        raise RequestValidationError("QR code is not active for this makerspace.")
    return qr


def _locked_qrs_for_payloads(makerspace, payloads):
    unique_payloads = set(payloads)
    qrs_by_payload = {
        qr.payload: qr
        for qr in QrCode.objects.select_for_update()
        .filter(
            payload__in=unique_payloads,
            makerspace=makerspace,
            status=QrCode.Status.ACTIVE,
        )
        .order_by("pk")
    }
    if len(qrs_by_payload) != len(unique_payloads):
        raise RequestValidationError("QR code is not active for this makerspace.")
    return [qrs_by_payload[payload] for payload in payloads]


def _reject_overlapping_checkout_targets(qrs):
    box_ids = {
        qr.target_id for qr in qrs if qr.target_type == QrCode.TargetType.BOX
    }
    asset_ids = {
        qr.target_id for qr in qrs if qr.target_type == QrCode.TargetType.ASSET
    }
    if box_ids and asset_ids and InventoryAsset.objects.filter(
        pk__in=asset_ids,
        box_id__in=box_ids,
        makerspace_id__in={qr.makerspace_id for qr in qrs},
    ).exists():
        raise InvalidTransition(
            "A scanned tool is inside a scanned box; scan either the box or the tool, not both."
        )


def _checkout_target(qr, *, require_public=True, stock_before=None):
    if qr.target_type == QrCode.TargetType.PRODUCT:
        product = _eligible_product(
            qr.target_id, qr.makerspace, require_public=require_public
        )
        if product.tracking_mode == TrackingMode.INDIVIDUAL:
            raise RequestValidationError(
                "Individual-tracked products require a scanned asset QR."
            )
        _issue_product(product, 1, stock_before=stock_before)
        return product.name, {product: 1}, [], None
    if qr.target_type == QrCode.TargetType.ASSET:
        asset = _eligible_asset(
            qr.target_id, qr.makerspace, require_public=require_public
        )
        _issue_product(asset.product, 1, stock_before=stock_before)
        asset.status = InventoryAsset.Status.ISSUED
        asset.save(update_fields=["status", "updated_at"])
        return asset.asset_tag, {asset.product: 1}, [asset.id], None
    return _checkout_box(qr, require_public=require_public, stock_before=stock_before)


def _checkout_box(qr, *, require_public=True, stock_before=None):
    box = Box.objects.select_for_update().filter(pk=qr.target_id, makerspace=qr.makerspace).first()
    if box is None or not box.is_active:
        raise RequestValidationError("Box is not available for public self-checkout.")
    if PublicToolLoan.objects.filter(
        makerspace=qr.makerspace,
        container=box,
        status=PublicToolLoan.Status.CHECKED_OUT,
    ).exists() or _reviewed_request_holds_box(box):
        raise RequestValidationError("This box is already checked out.")
    if box_requires_separate_contents(box):
        raise RequestValidationError(
            "This box requires separate contents selection. Scan individual units "
            "using their own QR codes; for a staff handout, select the container "
            "and contents separately."
        )
    product_filters = {
        "box": box,
        "is_archived": False,
        "available_quantity__gte": 1,
    }
    if require_public:
        product_filters.update(
            {
                "is_public": True,
                "public_self_checkout_enabled": True,
            }
        )
    products = list(
        InventoryProduct.objects.select_for_update().filter(**product_filters).order_by("pk")
    )
    if not products:
        raise RequestValidationError("Box has no public self-checkout items.")
    if any(product.tracking_mode == TrackingMode.INDIVIDUAL for product in products):
        raise RequestValidationError(
            "Individual-tracked products require a scanned asset QR."
        )
    issued_quantities = Counter()
    for product in products:
        _issue_product(product, 1, stock_before=stock_before)
        issued_quantities[product] += 1
    return box.label, dict(issued_quantities), [], box


def _reviewed_request_holds_box(box):
    # The reverse of handover_boxes.active_public_container_loan_exists: an accepted
    # assignment or outstanding reviewed loan holds the box against other handouts.
    return holding_requests(box).exists()


def _eligible_product(pk, makerspace, *, require_public=True):
    product = InventoryProduct.objects.select_for_update().filter(pk=pk, makerspace=makerspace).first()
    if product is None or product.is_archived:
        raise RequestValidationError("Tool is not enabled for public self-checkout.")
    if require_public and (
        not product.is_public or not product.public_self_checkout_enabled
    ):
        raise RequestValidationError("Tool is not enabled for public self-checkout.")
    return product


def _eligible_asset(pk, makerspace, *, require_public=True):
    asset = (
        InventoryAsset.objects.select_for_update(of=("self",))
        .select_related("product")
        .filter(pk=pk, makerspace=makerspace)
        .first()
    )
    if asset is None or asset.status != InventoryAsset.Status.AVAILABLE:
        raise RequestValidationError("Asset is not available for public self-checkout.")
    if require_public and not asset.public_self_checkout_enabled:
        raise RequestValidationError("Asset is not enabled for public self-checkout.")
    asset.product = _eligible_product(
        asset.product_id, makerspace, require_public=require_public
    )
    return asset


def _issue_product(product, quantity, *, stock_before=None):
    # Friendly public-facing guard (-> 400) before delegating the actual count
    # mutation to the Inventory Availability module, which owns the math.
    if product.available_quantity < quantity:
        raise RequestValidationError("Tool is not currently available.")
    if stock_before is not None:
        stock_before.setdefault(product.pk, stock_snapshot(product))
    availability.issue_available(product, quantity)


def _issued_request(
    makerspace,
    requester,
    requester_username,
    product_quantities,
    *,
    requester_name="",
    contact_email="",
    contact_phone="",
    return_due_at=None,
    requested_for="Public QR self-checkout",
    issued_by=None,
):
    return _create_issued_request(
        makerspace,
        requester,
        requester_username,
        product_quantities,
        requester_name=requester_name,
        contact_email=contact_email,
        contact_phone=contact_phone,
        return_due_at=return_due_at,
        requested_for=requested_for,
        issued_by=issued_by or requester,
    )


def _create_issued_request(
    makerspace,
    requester,
    requester_username,
    product_quantities,
    *,
    requester_name="",
    contact_email="",
    contact_phone="",
    return_due_at=None,
    requested_for,
    issued_by,
):
    request = HardwareRequest.objects.create(
        makerspace=makerspace,
        requester=requester,
        requester_username=requester_username,
        requester_name=requester_name.strip(),
        requester_contact_email=contact_email.strip(),
        requester_contact_phone=contact_phone.strip(),
        status=HardwareRequest.Status.ISSUED,
        requested_for=requested_for,
        issued_by=issued_by,
        issued_at=timezone.now(),
        return_due_at=return_due_at,
    )
    HardwareRequestItem.objects.bulk_create(
        [
            HardwareRequestItem(
                request=request,
                product=product,
                requested_quantity=quantity,
                accepted_quantity=quantity,
                issued_quantity=quantity,
            )
            for product, quantity in product_quantities.items()
        ]
    )
    return request


def _return_request_items(request, *, quarantine=False, assets=()):
    """Return every outstanding unit; `quarantine` parks them on the needs-fix shelf.

    A problem-reported return quarantines the units (issued -> needs_fix, assets ->
    MAINTENANCE) so nobody can check a possibly broken tool out before triage. The
    request line records them in `needs_fix_quantity`, which is what triage settles.
    Without quarantine the caller flips the (already locked) assets to AVAILABLE.
    """
    items = list(request.items.select_for_update())
    outstanding_items = [
        (item, item.issued_quantity - item.returned_quantity)
        for item in items
        if item.issued_quantity - item.returned_quantity > 0
    ]
    if not outstanding_items:
        return []

    product_ids = {item.product_id for item, _outstanding in outstanding_items}
    locked_products = {
        product.pk: product
        for product in InventoryProduct.objects.select_for_update()
        .filter(pk__in=product_ids)
        .order_by("pk")
    }
    movement = []
    for item, outstanding in outstanding_items:
        product = locked_products[item.product_id]
        before = stock_snapshot(product)
        if quarantine:
            product_assets = [asset for asset in assets if asset.product_id == product.pk]
            availability.quarantine_returned(product, outstanding, product_assets)
            item.needs_fix_quantity += outstanding
        else:
            availability.return_to_available(product, outstanding)
        item.returned_quantity += outstanding
        item.save(update_fields=["returned_quantity", "needs_fix_quantity"])
        movement.append({
            "item_id": item.pk, "product_id": product.pk, "returned": outstanding,
            "delta_issued": -outstanding,
            "before": before, "after": stock_snapshot(product),
            "delta_available": 0 if quarantine else outstanding,
            "delta_needs_fix": outstanding if quarantine else 0,
        })
    return movement

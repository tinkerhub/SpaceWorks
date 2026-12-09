import hashlib
import json

from django.db.models import Q
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.hardware_requests.asset_link_models import HardwareRequestItemAsset
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.operations.models import StockTransfer


def transfer_fingerprint(data, destination_id):
    payload = {
        "destination_makerspace_id": destination_id,
        "source_container_id": data.get("source_container_id"),
        "destination_container_id": data.get("destination_container_id"),
        "reason": data["reason"],
        "lines": [
            {
                "product_id": line.get("product_id"), "asset_id": line.get("asset_id"),
                "quantity": line.get("quantity", 1), "from_status": line.get("from_status", ""),
                "to_status": line.get("to_status", ""), "notes": line.get("notes", ""),
            }
            for line in data["lines"]
        ],
    }
    contents = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(contents.encode()).hexdigest()


def prior_transfer(actor, source, key, fingerprint):
    event = AuditLog.objects.filter(
        actor=actor, makerspace=source, action="stock_transfer.applied",
        target_type=StockTransfer._meta.label_lower, meta__idempotency_key=key,
    ).values("target_id", "meta").first()
    if event is None:
        return None
    if event["meta"]["fingerprint"] != fingerprint:
        raise ValidationError({"idempotency_key": "This key was used for a different transfer."})
    return StockTransfer.objects.get(pk=event["target_id"], source_makerspace=source)


def lock_transfer_products(line_data, source_id, destination_id, destination):
    asset_ids = {line["asset_id"] for line in line_data if line.get("asset_id")}
    direct_product_ids = {line["product_id"] for line in line_data if line.get("product_id")}
    # Follow handover's asset-before-product order and lock every product the transfer could
    # touch (both source and destination) in the same order as request approval.
    assets = dict(InventoryAsset.objects.select_for_update().filter(
        pk__in=asset_ids, makerspace_id=source_id,
    ).order_by("pk").values_list("pk", "product_id"))
    source_names = dict(InventoryProduct.objects.filter(
        pk__in=direct_product_ids, makerspace_id=source_id,
    ).values_list("pk", "name"))
    if set(assets) != asset_ids or set(source_names) != direct_product_ids:
        raise Http404
    name_filter = Q(pk__in=[])
    for name in sorted(set(source_names.values())):
        name_filter |= Q(name__iexact=name)
    candidates = Q(pk__in=(set(source_names) | set(assets.values()))) | (
        Q(makerspace_id=destination_id, box=destination, is_archived=False) & name_filter
    )
    locked = list(InventoryProduct.objects.select_for_update().filter(candidates).order_by("pk"))
    if any(product.name != source_names[product.pk] for product in locked if product.pk in source_names):
        raise ValidationError({"product_id": "A source item changed while waiting. Retry the transfer."})
    return {product.pk for product in locked}


def first_locked_destination(queryset, locked_ids):
    product = queryset.order_by("pk").first()
    if product is not None and product.pk not in locked_ids:
        raise ValidationError({"product_id": "The destination item changed while waiting. Retry the transfer."})
    return product


# A transfer may shelve, damage-flag or restore a unit that is in the building; it can
# never mint a reservation, an issue or a loss -- those belong to the request and return
# workflows, which also own the loan records the asset row must stay consistent with.
TRANSFER_TARGET_STATUSES = frozenset(
    {
        InventoryAsset.Status.AVAILABLE,
        InventoryAsset.Status.MAINTENANCE,
        InventoryAsset.Status.DAMAGED,
    }
)


def assert_asset_transferable(asset, to_status):
    """Checked under the asset row lock the caller already holds."""
    if to_status and to_status not in TRANSFER_TARGET_STATUSES:
        raise ValidationError(
            {"to_status": "Transfers can only set an asset to available, maintenance or damaged."}
        )
    if asset.status in {InventoryAsset.Status.ISSUED, InventoryAsset.Status.RESERVED}:
        raise ValidationError({"asset_id": "An issued or reserved asset cannot be transferred."})
    on_loan = PublicToolLoan.objects.filter(
        makerspace_id=asset.makerspace_id,
        status=PublicToolLoan.Status.CHECKED_OUT,
        asset_ids__contains=[asset.id],
    ).exists() or HardwareRequestItemAsset.objects.filter(
        asset=asset,
        outcome=HardwareRequestItemAsset.Outcome.ISSUED,
        request_item__request__status__in=(
            HardwareRequest.Status.ISSUED,
            HardwareRequest.Status.PARTIALLY_RETURNED,
        ),
    ).exists()
    if on_loan:
        raise ValidationError({"asset_id": "An asset on an open loan cannot be transferred."})

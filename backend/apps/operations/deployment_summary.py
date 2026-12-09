from django.db.models import Count, Q, Sum

from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.makerspaces.module_registry import module_available
from apps.operations.report_scope import eligible_makerspaces


def deployment_inventory_summary(*, limit=None):
    spaces = eligible_makerspaces().order_by("pk").values_list("pk", "enabled_modules")
    if limit is not None:
        spaces = spaces[:limit]
    spaces = dict(spaces)
    empty = {
        "products": 0, "assets": 0, "active_loans": 0, "available_quantity": 0,
        "issued_quantity": 0, "damaged_quantity": 0, "missing_quantity": 0,
    }
    results = {pk: {"makerspace_id": pk, **empty} for pk in spaces}
    visible = Q(is_archived=False)
    products = InventoryProduct.objects.filter(makerspace_id__in=spaces).order_by().values("makerspace_id")
    for row in products.annotate(
        products=Count("pk", filter=visible), available_quantity=Sum("available_quantity", filter=visible),
        issued_quantity=Sum("issued_quantity"), damaged_quantity=Sum("damaged_quantity", filter=visible),
        missing_quantity=Sum("lost_quantity", filter=visible),
    ):
        results[row.pop("makerspace_id")].update({key: value or 0 for key, value in row.items()})
    loans = HardwareRequest.objects.filter(
        makerspace_id__in=spaces,
        status__in=(HardwareRequest.Status.ISSUED, HardwareRequest.Status.PARTIALLY_RETURNED),
    )
    for row in loans.order_by().values("makerspace_id").annotate(count=Count("pk")):
        results[row["makerspace_id"]]["active_loans"] = row["count"]
    if module_available("asset_units"):
        asset_spaces = [pk for pk, modules in spaces.items() if "asset_units" in (modules or [])]
        assets = InventoryAsset.objects.filter(makerspace_id__in=asset_spaces, product__is_archived=False)
        for row in assets.exclude(status=InventoryAsset.Status.RETIRED).order_by().values(
            "makerspace_id",
        ).annotate(count=Count("pk")):
            results[row["makerspace_id"]]["assets"] = row["count"]
    return {"results": list(results.values())}

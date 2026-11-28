"""Unarchiving an item brings it (and its live units) back under the managed quotas.

An archived item and its units are outside the `products`/`assets` counters, so the
unarchive is a creation as far as the quota is concerned. The staff API PATCH and the
`/control/` change form both lock through here, so neither can bring an item back past
the limit. On a self-host `limits.check_quota` is a no-op (no managed limits).
"""

from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.makerspaces import limits
from apps.makerspaces.models import Makerspace


def lock_product(product, *, unarchiving):
    """Row-lock `product`; when `unarchiving` an archived item, check the quotas first.

    Makerspace row before the product row (the module_install and quota lock order).
    Must run inside the caller's transaction. Raises the DRF `ValidationError`
    (`{"limit": ...}`, code `limit_reached`) that `limits.check_quota` raises.
    """
    if unarchiving:
        Makerspace.objects.select_for_update().get(pk=product.makerspace_id)
    locked = InventoryProduct.objects.select_for_update().get(pk=product.pk)
    if unarchiving and locked.is_archived:
        limits.check_quota(locked.makerspace, "products", adding=1)
        units = locked.assets.exclude(status=InventoryAsset.Status.RETIRED).count()
        if units:
            limits.check_quota(locked.makerspace, "assets", adding=units)
    return locked

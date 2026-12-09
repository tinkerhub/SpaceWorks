from rest_framework.exceptions import ValidationError

from apps.inventory import availability
from apps.inventory.models import InventoryProduct, TrackingMode
from apps.inventory.stock_audit import stock_snapshot
from apps.makerspaces import limits
from apps.operations.transfer_admission import first_locked_destination


def move_quantity_stock(source_product, destination_container, quantity, locked_ids):
    if source_product.tracking_mode == TrackingMode.INDIVIDUAL:
        raise ValidationError(
            {"product_id": "Individual-tracked products must be moved by asset."}
        )
    if quantity > source_product.available_quantity:
        raise ValidationError(
            {"quantity": "Cannot transfer more than the available stock."}
        )

    destination_product = _destination_product(source_product, destination_container, locked_ids)
    if _can_move_source_row(source_product, destination_product, quantity):
        source_product.box = destination_container
        source_product.save(update_fields=["box", "updated_at"])
        return source_product, None

    if destination_product is None:
        destination_product = _create_destination_product(
            source_product,
            destination_container,
        )
        locked_ids.add(destination_product.pk)

    before = stock_snapshot(destination_product)
    source_product, destination_product = availability.transfer_available_quantity(
        source_product,
        destination_product,
        quantity,
    )
    return destination_product, {"before": before, "after": stock_snapshot(destination_product)}


def _can_move_source_row(source_product, destination_product, quantity):
    return (
        destination_product is None
        and quantity == source_product.available_quantity
        and source_product.total_quantity == source_product.available_quantity
        and source_product.reserved_quantity == 0
        and source_product.issued_quantity == 0
        and source_product.damaged_quantity == 0
        and source_product.lost_quantity == 0
        and source_product.needs_fix_quantity == 0
    )


def _destination_product(source_product, destination_container, locked_ids):
    queryset = InventoryProduct.objects.filter(
        makerspace=source_product.makerspace,
        box=destination_container,
        name__iexact=source_product.name,
        tracking_mode=TrackingMode.QUANTITY,
        is_archived=False,
    )
    if source_product.category_id:
        queryset = queryset.filter(category_id=source_product.category_id)
    else:
        queryset = queryset.filter(category__isnull=True)
    return first_locked_destination(queryset.exclude(pk=source_product.pk), locked_ids)


def _create_destination_product(source_product, destination_container):
    # A split row is a new product against the managed quota (a no-op on self-hosts).
    # apply_stock_transfer already holds this makerspace row lock, so it serializes.
    limits.check_quota(source_product.makerspace, "products", adding=1)
    return InventoryProduct.objects.create(
        makerspace=source_product.makerspace,
        box=destination_container,
        category=source_product.category,
        name=source_product.name,
        description=source_product.description,
        tracking_mode=TrackingMode.QUANTITY,
        total_quantity=0,
        available_quantity=0,
        storage_location=source_product.storage_location,
        is_public=False,
        public_self_checkout_enabled=False,
        show_public_count=False,
        public_availability_mode=source_product.public_availability_mode,
    )

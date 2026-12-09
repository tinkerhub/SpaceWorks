from apps.inventory.availability_manual_adjustments import adjust_manual_quantities
from apps.inventory.availability_reservations import release_request_reservation
from apps.inventory.availability_quarantine import (
    quarantine_returned,
    settle_quarantine,
    settle_report_quantity,
)
from apps.inventory.availability_assets import (
    ASSET_QUANTITY_BUCKETS,
    ASSET_QUANTITY_FIELDS,
    lock_asset_for_inventory_edit,
    move_asset_status,
    reconcile_individual_product_from_assets,
    retire_asset,
)
from apps.inventory.availability_quantities import (
    adjust_quantities,
    apply_stocktake_delta,
    consume_available,
    issue_available,
    move_available_to_triage_bucket,
    return_to_available,
    transfer_available_quantity,
)
from apps.inventory.availability_needs_fix import (
    move_available_to_needs_fix,
    repair_from_needs_fix,
    scrap_from_needs_fix,
)
from apps.inventory.availability_requests import (
    REJECT_NEEDS_FIX,
    REJECT_REMOVE,
    assert_individual_assets_available,
    issue_items,
    reserve_for_request,
    return_items,
)
from apps.inventory.availability_conversion import convert_to_individual, convert_to_quantity
from apps.inventory.availability_tracking import (
    AVAILABILITY_OWNED_FIELDS,
    change_tracking_mode,
)
from apps.inventory.availability_types import (
    InsufficientStock,
    StaleStockCount,
    TrackingModeChangeRefused,
)

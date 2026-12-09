"""Convert a stocked item between quantity tracking and individual (unit) tracking.

`change_tracking_mode` only switches empty products, because the two modes read the
same buckets differently. These two services are the stocked-product path: each one
rewrites the backing so the bucket counts survive the switch unchanged.

* quantity -> individual creates one asset row per counted unit, in the matching
  status, so the asset-derived buckets equal the old counters.
* individual -> quantity keeps the asset-derived counters, retires every unit row and
  revokes its active QR, so no label keeps resolving to a unit nobody counts.

Neither may run while stock is reserved or out, or while a self-checkout problem report
on the item awaits triage: a reservation, loan or pending triage is tied to the current
backing (asset rows for individual, plain counters for quantity).

Both run inside the caller's transaction.atomic(), after the caller took the
makerspace module lock (`require_module_locked`). Refusals raise
TrackingModeChangeRefused (409 `tracking_mode_locked`) with an actionable message.
"""

from django.db import connection
from django.utils import timezone

from apps.inventory.asset_qr_revocation import (
    lock_active_asset_qrs,
    refuse_if_on_active_loan,
    revoke_locked_asset_qrs,
)
from apps.inventory.asset_tags import next_asset_tags
from apps.inventory.availability_assets import (
    ASSET_QUANTITY_FIELDS,
    reconcile_individual_product_from_assets,
)
from apps.inventory.availability_tracking import open_request_holds
from apps.inventory.availability_types import TrackingModeChangeRefused
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode

# One asset row per unit: a 10 000-piece resistor reel is not a unit-tracked item.
MAX_CONVERT_UNITS = 500
_COUNT_FIELDS = ("total_quantity", *ASSET_QUANTITY_FIELDS)
_UNIT_STATUS_FOR_BUCKET = (
    ("available_quantity", InventoryAsset.Status.AVAILABLE),
    ("damaged_quantity", InventoryAsset.Status.DAMAGED),
    ("lost_quantity", InventoryAsset.Status.LOST),
    # The fix shelf: individual units on it are MAINTENANCE (see fix-status "shelve").
    ("needs_fix_quantity", InventoryAsset.Status.MAINTENANCE),
)
_BUSY_UNIT = (InventoryAsset.Status.RESERVED, InventoryAsset.Status.ISSUED)


def _require_atomic(name):
    if not connection.in_atomic_block:
        raise RuntimeError(f"{name} must be called inside transaction.atomic().")


def _counts(product):
    return {field: getattr(product, field) for field in _COUNT_FIELDS}


def _refuse_open_request(product, verb):
    if open_request_holds(product.pk):
        raise TrackingModeChangeRefused(
            f"{product.name} is on an accepted or issued request. "
            f"{verb} after that request is returned or closed."
        )


def _refuse_untriaged_problem_report(product, verb):
    # Triage settles a report's units on the backing the item had when they came back
    # (counters for quantity, the loan's unit rows for individual); converting in between
    # would leave triage nothing to move.
    from apps.hardware_requests.models import PublicProblemReport

    if PublicProblemReport.objects.filter(
        resolved_at__isnull=True, request__items__product_id=product.pk
    ).exists():
        raise TrackingModeChangeRefused(
            f"{product.name} has a problem report awaiting triage. "
            f"Triage it in Accountability first, then {verb.lower()}."
        )


def convert_to_individual(product, actor):
    """Give every counted unit its own asset row; returns the locked product."""
    from apps.audit import services as audit
    from apps.makerspaces import limits

    _require_atomic("convert_to_individual")
    locked = (
        InventoryProduct.objects.select_for_update(of=("self",))
        .select_related("makerspace")
        .get(pk=product.pk)
    )
    name = locked.name
    if locked.tracking_mode != TrackingMode.QUANTITY:
        raise TrackingModeChangeRefused(f"{name} already tracks individual units.")
    held = locked.reserved_quantity + locked.issued_quantity
    if held:
        raise TrackingModeChangeRefused(
            f"{held} unit(s) of {name} are on open requests or loans "
            f"({locked.reserved_quantity} reserved, {locked.issued_quantity} issued). "
            "Convert after they are returned."
        )
    _refuse_open_request(locked, "Convert")
    _refuse_untriaged_problem_report(locked, "Convert")
    live = (
        InventoryAsset.objects.filter(product_id=locked.pk)
        .exclude(status=InventoryAsset.Status.RETIRED)
        .count()
    )
    if live:
        raise TrackingModeChangeRefused(
            f"{name} still has {live} unit record(s) from earlier unit tracking. "
            "Retire them before converting."
        )
    plan = [(status, getattr(locked, field)) for field, status in _UNIT_STATUS_FOR_BUCKET]
    unit_count = sum(count for _status, count in plan)
    if unit_count != locked.total_quantity:
        raise TrackingModeChangeRefused(
            f"{name}'s counts do not add up (total {locked.total_quantity}, buckets "
            f"{unit_count}). Correct them with Adjust quantities before converting."
        )
    if unit_count > MAX_CONVERT_UNITS:
        raise TrackingModeChangeRefused(
            f"{name} has {unit_count} units; converting creates one record per unit and "
            f"is limited to {MAX_CONVERT_UNITS}. Keep it quantity-tracked."
        )
    # Match the caller's lock mode so an in-flight workflow can still write its audit FK.
    limits.check_quota(locked.makerspace, "assets", adding=unit_count, no_key=True)

    before = _counts(locked)
    statuses = [status for status, count in plan for _ in range(count)]
    InventoryAsset.objects.bulk_create([
        InventoryAsset(
            makerspace_id=locked.makerspace_id,
            product=locked,
            box_id=locked.box_id,
            asset_tag=tag,
            status=status,
            notes=f"Unit #{number}, converted from quantity tracking",
        )
        for (number, tag), status in zip(next_asset_tags(locked, unit_count), statuses)
    ])
    locked.tracking_mode = TrackingMode.INDIVIDUAL
    locked.save(update_fields=["tracking_mode", "updated_at"])
    reconcile_individual_product_from_assets(locked)
    if _counts(locked) != before:
        # Rolls the whole conversion back with the caller's transaction.
        raise TrackingModeChangeRefused(
            f"Converting {name} would have changed its counts; nothing was changed."
        )
    audit.record(
        actor,
        "inventory.converted_to_units",
        makerspace=locked.makerspace,
        target=locked,
        meta={"units_created": unit_count, **{status.value: count for status, count in plan}},
    )
    return locked


def convert_to_quantity(product, actor):
    """Fold unit rows back into plain counters; returns the locked product."""
    from apps.audit import services as audit

    _require_atomic("convert_to_quantity")
    # Handover lock order: QR rows, then asset rows, then the product row.
    live = InventoryAsset.objects.filter(product_id=product.pk).exclude(
        status=InventoryAsset.Status.RETIRED
    )
    qrs = lock_active_asset_qrs(product.makerspace_id, live.values_list("pk", flat=True))
    assets = list(live.select_for_update().order_by("pk"))
    # Pick up a QR minted for a unit between the snapshot and the asset lock.
    qrs = lock_active_asset_qrs(product.makerspace_id, [asset.pk for asset in assets])
    locked = (
        InventoryProduct.objects.select_for_update(of=("self",))
        .select_related("makerspace")
        .get(pk=product.pk)
    )
    name = locked.name
    if locked.tracking_mode != TrackingMode.INDIVIDUAL:
        raise TrackingModeChangeRefused(f"{name} already tracks quantities.")
    busy = [asset.asset_tag for asset in assets if asset.status in _BUSY_UNIT]
    if busy:
        raise TrackingModeChangeRefused(
            f"{len(busy)} unit(s) of {name} are reserved or issued ({', '.join(busy[:5])}"
            f"{', ...' if len(busy) > 5 else ''}). Convert after they are returned."
        )
    refuse_if_on_active_loan(
        locked.makerspace, qrs,
        lambda qr: f"A unit of {name} is on an open loan. Convert after it is returned.",
        error=TrackingModeChangeRefused,
    )
    _refuse_open_request(locked, "Convert")
    _refuse_untriaged_problem_report(locked, "Convert")
    reconcile_individual_product_from_assets(locked)
    if locked.reserved_quantity or locked.issued_quantity:
        raise TrackingModeChangeRefused(
            f"{locked.reserved_quantity + locked.issued_quantity} unit(s) of {name} are "
            "held for requests. Convert after they are returned or released."
        )

    locked.tracking_mode = TrackingMode.QUANTITY
    locked.save(update_fields=["tracking_mode", "updated_at"])
    InventoryAsset.objects.filter(pk__in=[asset.pk for asset in assets]).update(
        status=InventoryAsset.Status.RETIRED, updated_at=timezone.now()
    )
    revoked = revoke_locked_asset_qrs(actor, locked.makerspace, qrs, reason="converted_to_quantity")
    audit.record(
        actor,
        "inventory.converted_to_quantity",
        makerspace=locked.makerspace,
        target=locked,
        meta={"units_retired": len(assets), "revoked_qr_ids": revoked, **_counts(locked)},
    )
    return locked

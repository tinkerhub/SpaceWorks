from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.inventory.stock_audit import stock_snapshot
from apps.makerspaces.guards import require_module_locked
from apps.notifications.emit import emit_notification
from apps.operations.models import (
    StocktakeLine,
    StocktakeSession,
)
from apps.operations.services_shared import _container
from apps.operations.stocktake_authority import require_stocktake_reviewer
from apps.operations.services_stocktake_helpers import (
    StocktakeLineSkipped,
    _apply_ledger_entries,
    _asset_bucket,
    _ledger_entries_for_line,
    _product_expected,
    _record_adjustment,
    _reject_duplicate_line,
    _validate_asset_count,
    _validate_item_container,
    _validate_line_container,
    _validate_line_fresh,
    _validate_line_scope,
    _lock_stocktake_subjects,
    _validate_product_count,
    skipped_reason,
)


def _locked_session(stocktake):
    """Lock the makerspace (module gate) and then the session, always in that order.

    The makerspace row is the one `module_install` locks, so a stocktake mutation and a
    concurrent `stocktake` uninstall serialize instead of racing; taking it before the
    session row keeps one lock order across every workflow step.
    """
    require_module_locked(stocktake.makerspace_id, "stocktake", no_key=True)
    return StocktakeSession.objects.select_for_update().get(pk=stocktake.pk)


def create_stocktake(actor, makerspace, data):
    container = _container(data.get("container_id"), makerspace.id)
    with transaction.atomic():
        require_module_locked(makerspace.id, "stocktake")
        stocktake = StocktakeSession.objects.create(
            makerspace=makerspace,
            container=container,
            started_by=actor,
            notes=data.get("notes", ""),
        )
        audit.record(actor, "stocktake.created", makerspace=makerspace, target=stocktake)
    return stocktake


def resolve_scan_target(actor, stocktake, payload):
    from apps.accounts import rbac
    from apps.boxes.access import qr_for_action
    from apps.boxes.models import Box, QrCode

    qr = qr_for_action(actor, rbac.Action.VIEW_INVENTORY, payload=payload, status=QrCode.Status.ACTIVE)
    if qr.makerspace_id != stocktake.makerspace_id:
        raise ValidationError("QR belongs to a different makerspace.")
    if qr.target_type == QrCode.TargetType.BOX:
        box = get_object_or_404(Box, pk=qr.target_id, makerspace_id=stocktake.makerspace_id)
        return {"type": "box", "container_id": box.id, "label": box.label, "code": box.code}
    if qr.target_type == QrCode.TargetType.ASSET:
        asset = get_object_or_404(
            InventoryAsset.objects.select_related("product"),
            pk=qr.target_id, makerspace_id=stocktake.makerspace_id,
        )
        return {
            "type": "asset",
            "asset_id": asset.id,
            "product_id": asset.product_id,
            "asset_tag": asset.asset_tag,
            "product": asset.product.name,
            "status": asset.status,
            "container_id": asset.box_id,
        }
    product = get_object_or_404(
        InventoryProduct, pk=qr.target_id, makerspace_id=stocktake.makerspace_id
    )
    return {
        "type": "product", "product_id": product.id, "name": product.name,
        "container_id": product.box_id, "tracking_mode": product.tracking_mode,
    }


def add_stocktake_line(actor, stocktake, data):
    with transaction.atomic():
        locked = _locked_session(stocktake)
        if locked.status not in {StocktakeSession.Status.DRAFT, StocktakeSession.Status.COUNTING}:
            raise ValidationError("Cannot add count lines after stocktake is completed.")
        product = None
        asset = None
        expected = 0
        condition = data.get("condition") or StocktakeLine.Condition.AVAILABLE
        container = _container(data.get("container_id"), locked.makerspace_id)
        _validate_line_container(locked, container)
        if data.get("asset_id"):
            asset = get_object_or_404(
                InventoryAsset.objects.select_for_update(), pk=data["asset_id"],
                makerspace_id=locked.makerspace_id
            )
            _validate_asset_count(asset, data["counted_quantity"])
            _validate_item_container(locked, container, asset=asset)
            expected = 1 if _asset_bucket(asset.status) == condition else 0
        else:
            product = get_object_or_404(
                InventoryProduct.objects.select_for_update(), pk=data["product_id"],
                makerspace_id=locked.makerspace_id
            )
            _validate_product_count(product)
            _validate_item_container(locked, container, product=product)
            expected = _product_expected(product, condition)
        _reject_duplicate_line(locked, product, asset, condition, container)
        counted = data["counted_quantity"]
        try:
            line = StocktakeLine.objects.create(
                stocktake=locked,
                product=product,
                asset=asset,
                container=container,
                expected_quantity=expected,
                counted_quantity=counted,
                variance_quantity=counted - expected,
                condition=condition,
                notes=data.get("notes", ""),
            )
        except IntegrityError as exc:
            raise ValidationError("Duplicate stocktake line.") from exc
        audit.record(
            actor, "stocktake.line_counted", makerspace=locked.makerspace, target=locked,
            meta={
                "line_id": line.id,
                "counted_snapshot": {
                    "product_id": product.pk if product else asset.product_id,
                    "asset_id": asset.pk if asset else None,
                    "box_id": (asset or product).box_id,
                    "asset_status": asset.status if asset else None,
                    "expected_quantity": expected,
                    "counted_quantity": counted,
                    "condition": condition,
                },
            },
        )
        return line


def complete_stocktake(actor, stocktake):
    with transaction.atomic():
        locked = _locked_session(stocktake)
        if locked.status != StocktakeSession.Status.COUNTING:
            raise ValidationError("Only counting stocktakes can be completed.")
        locked.status = StocktakeSession.Status.COMPLETED
        locked.completed_at = timezone.now()
        locked.completed_by = actor
        locked.save(update_fields=["status", "completed_at", "completed_by"])
        audit.record(actor, "stocktake.completed", makerspace=locked.makerspace, target=locked)
        emit_notification(
            locked.makerspace,
            level="info",
            event="stocktake.completed",
            title="Stocktake awaiting approval",
            body=f"Stocktake #{locked.pk} was completed and is awaiting approval.",
        )
        return locked


def approve_stocktake(actor, stocktake):
    with transaction.atomic():
        locked = _locked_session(stocktake)
        require_stocktake_reviewer(actor, locked)
        if locked.status != StocktakeSession.Status.COMPLETED:
            raise ValidationError("Only completed stocktakes can be approved.")
        locked.status = StocktakeSession.Status.APPROVED
        locked.approved_by = actor
        locked.approved_at = timezone.now()
        locked.save(update_fields=["status", "approved_by", "approved_at"])
        # Self-approval is allowed; the stocktake row keeps both `completed_by` and
        # `approved_by`. The event records the completer too; the portable export
        # registries must classify that user id.
        audit.record(
            actor, "stocktake.approved", makerspace=locked.makerspace, target=locked,
            meta={
                "completed_by_id": locked.completed_by_id,
                "before": {"status": StocktakeSession.Status.COMPLETED}, "after": {"status": locked.status},
            },
        )
        return locked


def apply_stocktake_adjustments(actor, stocktake, *, keep_approved_if_all_skipped=False):
    with transaction.atomic():
        locked = _locked_session(stocktake)
        require_stocktake_reviewer(actor, locked)
        if locked.status != StocktakeSession.Status.APPROVED:
            raise ValidationError("Only approved stocktakes can be applied.")
        applied = []
        skipped = []
        lines = list(locked.lines.select_related("container").order_by("pk"))
        _lock_stocktake_subjects(lines)
        snapshots = _counted_snapshots(locked)
        for line in lines:
            # A line whose subject changed since the count is skipped (its savepoint
            # rolls back its own writes) so it cannot block every other line; a malformed
            # line raises a plain ValidationError and still refuses the whole apply.
            try:
                with transaction.atomic():
                    _validate_line_scope(locked, line)
                    product = _validate_line_fresh(locked, line, snapshots.get(line.pk))
                    before = stock_snapshot(product)
                    entries = _ledger_entries_for_line(actor, locked, line)
                    _apply_ledger_entries(entries)
                    _record_adjustment(actor, locked, line, entries)
                    product.refresh_from_db()
                    applied.append({
                        "line_id": line.pk, "asset_id": line.asset_id, "product_id": product.pk,
                        "before": before, "after": stock_snapshot(product),
                        "movements": [
                            {
                                "ledger_entry_id": entry.pk, "bucket": entry.bucket,
                                "delta": entry.delta, "old_asset_status": entry.old_asset_status,
                                "new_asset_status": entry.new_asset_status,
                            }
                            for entry in entries
                        ],
                    })
            except StocktakeLineSkipped as exc:
                skipped.append(_skipped_line(line, skipped_reason(exc)))
                continue
        locked.skipped_lines = skipped
        if not applied and skipped and keep_approved_if_all_skipped:
            return locked
        locked.status = StocktakeSession.Status.APPLIED
        locked.save(update_fields=["status"])
        audit.record(
            actor, "stocktake.adjustments_applied", makerspace=locked.makerspace, target=locked,
            meta={
                "applied_lines": len(applied), "skipped_lines": skipped, "lines": applied,
                "before": {"status": StocktakeSession.Status.APPROVED}, "after": {"status": locked.status},
            },
        )
        return locked


def _counted_snapshots(stocktake):
    events = AuditLog.objects.filter(
        makerspace_id=stocktake.makerspace_id,
        target_type=stocktake._meta.label_lower,
        target_id=str(stocktake.pk),
        action="stocktake.line_counted",
        meta__has_key="counted_snapshot",
    ).values_list("meta", flat=True)
    return {event["line_id"]: event["counted_snapshot"] for event in events}


def _skipped_line(line, reason):
    subject = line.asset if line.asset_id else line.product
    label = ""
    if subject and subject.makerspace_id == line.stocktake.makerspace_id:
        label = subject.asset_tag if line.asset_id else subject.name
    return {
        "line_id": line.id,
        "product_id": line.product_id,
        "asset_id": line.asset_id,
        "label": label,
        "reason": reason,
    }

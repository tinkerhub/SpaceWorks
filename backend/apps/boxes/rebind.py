from django.db import IntegrityError, transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts import rbac
from apps.accounts.models import User
from apps.audit import services as audit
from apps.boxes.access import qr_for_action, target_for_rebind
from apps.boxes.exceptions import Conflict
from apps.boxes.asset_rebind import (
    OUTSTANDING_REQUEST_STATUSES,
    move_asset_across_makerspaces,
    preflight_asset_move,
)
from apps.boxes.models import QrCode, QrScanEvent
from apps.boxes.qr_admission import current_qr_actor, fresh_qr, qr_write
from apps.boxes.rebind_results import QrRebindResult
from apps.hardware_requests.asset_link_models import HardwareRequestItemAsset
from apps.hardware_requests.models import PublicToolLoan
from apps.hardware_requests.self_checkout_workflow import qr_has_active_loan
from apps.inventory.models import InventoryAsset, TrackingMode
from apps.makerspaces.guards import require_module

# A unit in one of these states is mid-workflow or gone; moving a label onto or off it
# would break the scan trail the issue/return evidence relies on.
UNREBINDABLE_ASSET_STATUSES = (
    InventoryAsset.Status.RESERVED,
    InventoryAsset.Status.ISSUED,
    InventoryAsset.Status.RETIRED,
    InventoryAsset.Status.LOST,
)


def preflight_rebind(user, qr_id, data):
    """Resolve and authorize every tenant without row locks or source-gate reads."""
    user = current_qr_actor(user)
    qr = qr_for_action(user, rbac.Action.MANAGE_QR, pk=qr_id)
    if qr.status != QrCode.Status.ACTIVE:
        raise ValidationError("QR code is not active.")
    require_module(qr.makerspace, "qr_management")
    if data.get("destination_makerspace_id") and qr.target_type == QrCode.TargetType.ASSET:
        move = preflight_asset_move(user, qr, data)
        return qr, None, move, {qr.makerspace_id, move["destination_makerspace_id"]}
    target = target_for_rebind(user, data["target_type"], data["target_id"], locked=False)
    _require_rebind_permission(
        user, qr, target, data["target_type"], target.makerspace_id != qr.makerspace_id,
    )
    return qr, target, None, {qr.makerspace_id, target.makerspace_id}


def rebind_qr_target(user, qr_id, data, *, admission=None):
    initial, target, move, makerspace_ids = admission or preflight_rebind(user, qr_id, data)
    with qr_write(makerspace_ids):
        user = current_qr_actor(user)
        qr = fresh_qr(user, initial, rbac.Action.MANAGE_QR, active=True)
        require_module(qr.makerspace, "qr_management")
        if move is not None:
            return move_asset_across_makerspaces(
                user, qr, move["destination_makerspace_id"],
                data.get("destination_product_id"), data.get("new_name", ""),
                request_target_id=data.get("target_id"), admitted=move,
            )
        return _rebind_locked(user, qr, target, data)


def _rebind_locked(user, qr, initial_target, data):
    if qr_has_active_loan(qr.makerspace, qr):
        raise Conflict("Cannot rebind a QR with an outstanding loan.")

    target_type = data["target_type"]
    target = target_for_rebind(
        user, target_type, data["target_id"], makerspace_id=initial_target.makerspace_id,
    )
    user = current_qr_actor(user)
    if not (rbac.can(user, rbac.Action.MANAGE_QR, qr.makerspace_id)
            and rbac.can(user, rbac.Action.EDIT_INVENTORY, target.makerspace_id)):
        raise PermissionDenied()
    require_module(qr.makerspace_id, "qr_management")
    cross = target.makerspace_id != qr.makerspace_id
    _require_rebind_permission(user, qr, target, target_type, cross, asset_move=False)
    _guard_rebind_targets(qr, target, target_type)
    if _target_has_qr(qr, target, target_type):
        raise Conflict("Target already has an active QR code.")

    old_meta = {
        "old_makerspace_id": qr.makerspace_id,
        "old_target_type": qr.target_type,
        "old_target_id": qr.target_id,
    }
    old_name = _target_name(target, target_type)
    qr.makerspace_id = target.makerspace_id
    qr.target_type = target_type
    qr.target_id = target.id
    try:
        with transaction.atomic():
            qr.save(update_fields=["makerspace", "target_type", "target_id", "updated_at"])
    except IntegrityError:
        raise Conflict("Target already has an active QR code.")

    new_name = data.get("new_name", "").strip()
    if new_name:
        _rename_target(user, target, target_type, old_name, new_name)
    QrScanEvent.objects.create(
        makerspace=qr.makerspace,
        qr_code=qr,
        actor=user,
        context=QrScanEvent.Context.REASSIGNMENT,
    )
    audit.record(
        user,
        "qr.rebound",
        makerspace=qr.makerspace,
        target=qr,
        meta={
            **old_meta,
            "new_makerspace_id": qr.makerspace_id,
            "new_target_type": target_type,
            "new_target_id": target.id,
            "new_name": new_name,
        },
    )
    return QrRebindResult(qr=qr)


def _guard_rebind_targets(qr, target, target_type):
    """Refuse a same-makerspace rebind whose old or new subject is not safe to relabel."""
    if target_type == QrCode.TargetType.PRODUCT:
        if target.tracking_mode == TrackingMode.INDIVIDUAL:
            raise ValidationError("Individual-tracked inventory requires unit QR codes.")
        if target.is_archived:
            raise ValidationError("Cannot bind a QR code to an archived item.")
    else:
        if target.product.is_archived:
            raise ValidationError("Cannot bind a QR code to a unit of an archived item.")
        _guard_asset_rebindable(target, qr.makerspace_id, "new")
    if qr.target_type == QrCode.TargetType.ASSET:
        old_asset = (
            InventoryAsset.objects.select_for_update()
            .filter(pk=qr.target_id, makerspace_id=qr.makerspace_id)
            .first()
        )
        if old_asset is not None:
            _guard_asset_rebindable(old_asset, qr.makerspace_id, "current")


def _guard_asset_rebindable(asset, makerspace_id, which):
    if asset.status in UNREBINDABLE_ASSET_STATUSES:
        raise Conflict(f"The {which} unit is {asset.get_status_display().lower()}; its QR code cannot be moved.")
    if HardwareRequestItemAsset.objects.filter(
        asset=asset,
        outcome=HardwareRequestItemAsset.Outcome.ISSUED,
        request_item__request__status__in=OUTSTANDING_REQUEST_STATUSES,
    ).exists() or PublicToolLoan.objects.filter(
        makerspace_id=makerspace_id,
        status=PublicToolLoan.Status.CHECKED_OUT,
        asset_ids__contains=[asset.id],
    ).exists():
        raise Conflict(f"The {which} unit is on an outstanding loan; its QR code cannot be moved.")


def _locked_target(user, target_type, target_id):
    return target_for_rebind(user, target_type, target_id)


def _require_rebind_permission(user, qr, target, target_type, cross, asset_move=False):
    if user.access_status != User.AccessStatus.ACTIVE:
        raise PermissionDenied()
    if cross:
        if not (
            rbac.can(user, rbac.Action.TRANSFER_STOCK, qr.makerspace_id)
            and rbac.can(user, rbac.Action.TRANSFER_STOCK, target.makerspace_id)
        ):
            raise PermissionDenied()
        if not asset_move and (
            qr.target_type != QrCode.TargetType.PRODUCT
            or target_type != QrCode.TargetType.PRODUCT
        ):
            raise ValidationError("Only products can be rebound across makerspaces.")
        require_module(target.makerspace, "qr_management")
        return
    allowed = rbac.can(user, rbac.Action.MANAGE_QR, qr.makerspace_id) and rbac.can(
        user,
        rbac.Action.EDIT_INVENTORY,
        qr.makerspace_id,
    )
    if not allowed:
        raise PermissionDenied()


def _target_has_qr(qr, target, target_type):
    return (
        QrCode.objects.select_for_update()
        .filter(
            makerspace_id=target.makerspace_id,
            target_type=target_type,
            target_id=target.id,
            status=QrCode.Status.ACTIVE,
        )
        .exclude(pk=qr.pk)
        .exists()
    )


def _target_name(target, target_type):
    if target_type == QrCode.TargetType.ASSET:
        return target.asset_tag
    return target.name


def _rename_target(user, target, target_type, old_name, new_name):
    if target_type == QrCode.TargetType.PRODUCT:
        target.name = new_name
        try:
            with transaction.atomic():
                target.save(update_fields=["name", "updated_at"])
        except IntegrityError as exc:
            raise ValidationError("The item could not be renamed; that name conflicts with another item.") from exc
    else:
        target.asset_tag = new_name
        try:
            with transaction.atomic():
                target.save(update_fields=["asset_tag", "updated_at"])
        except IntegrityError as exc:
            raise ValidationError("An asset with that tag already exists.") from exc
    audit.record(
        user,
        "inventory.renamed",
        makerspace=target.makerspace,
        target=target,
        meta={"old_name": old_name, "new_name": new_name},
    )

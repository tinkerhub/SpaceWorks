"""Revoke the active QR labels of units that are leaving unit tracking.

Retiring a unit, or folding an item's units back into quantity tracking, must leave no
scannable label behind: a live asset QR would still resolve, and could still be
checked out, for a unit inventory no longer counts.

This is deliberately not `boxes.services.revoke_qr_code`. That service is the QR
console's action: it requires MANAGE_QR and the `qr_management` module, and takes
its own QR lock in a fresh admission. Here the revocation is a consequence of an
EDIT_INVENTORY decision already authorized by the caller, and it must run inside the
caller's transaction in the handover lock order -- QR rows, then asset rows, then the
product row -- so this module splits the lock from the write.
"""

from django.utils import timezone

from apps.inventory.availability_types import InsufficientStock


def lock_active_asset_qrs(makerspace_id, asset_ids):
    """Lock the active QR rows of these assets (pk order). Call before locking assets."""
    from apps.boxes.models import QrCode

    asset_ids = list(asset_ids)
    if not asset_ids:
        return []
    return list(
        QrCode.objects.select_for_update()
        .filter(
            makerspace_id=makerspace_id,
            target_type=QrCode.TargetType.ASSET,
            target_id__in=asset_ids,
            status=QrCode.Status.ACTIVE,
        )
        .order_by("pk")
    )


def refuse_if_on_active_loan(makerspace, locked_qrs, describe, *, error=InsufficientStock):
    """Refuse (raise ``error``) while any of these locked QRs is on a checked-out loan."""
    from apps.hardware_requests.self_checkout_workflow import qr_has_active_loan

    for qr in locked_qrs:
        if qr_has_active_loan(makerspace, qr):
            raise error(describe(qr))


def revoke_locked_asset_qrs(actor, makerspace, locked_qrs, *, reason):
    """Revoke QR rows already locked by `lock_active_asset_qrs`; audits each one."""
    from apps.audit import services as audit
    from apps.boxes.models import QrCode

    now = timezone.now()
    for qr in locked_qrs:
        qr.status = QrCode.Status.REVOKED
        qr.revoked_at = now
        qr.save(update_fields=["status", "revoked_at", "updated_at"])
        audit.record(
            actor,
            "qr.revoked",
            makerspace=makerspace,
            target=qr,
            meta={"reason": reason, "asset_id": qr.target_id},
        )
    return [qr.pk for qr in locked_qrs]

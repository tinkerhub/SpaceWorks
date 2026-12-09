import logging
import uuid

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.backup.custody import validate_deployment_custody
from apps.backup.errors import BackupBuildError
from apps.backup.full_format import COMPOUND_UNSUPPORTED
from apps.backup.manifest_dispatch import manifest_kind, verify_signed_manifest
from apps.backup.models import BackupArchive, DeploymentRecoveryState, RestoreOperation
from apps.backup.restore_decisions import (
    _locked_state,
    decide_restore as decide_restore,
    expire_restore_decision as expire_restore_decision,
    record_restore_diff as record_restore_diff,
)

logger = logging.getLogger(__name__)


ALLOWED_STAGE_TRANSITIONS = {
    RestoreOperation.Stage.REQUESTED: {RestoreOperation.Stage.CLAIMED},
    RestoreOperation.Stage.CLAIMED: {RestoreOperation.Stage.PREFLIGHT},
    RestoreOperation.Stage.PREFLIGHT: {RestoreOperation.Stage.QUIESCED},
    RestoreOperation.Stage.QUIESCED: {
        RestoreOperation.Stage.DB_RESTORING,
        RestoreOperation.Stage.ABORTED,
    },
    RestoreOperation.Stage.DB_RESTORING: {
        RestoreOperation.Stage.OBJECTS_RESTORING,
        RestoreOperation.Stage.ROLLING_BACK,
    },
    RestoreOperation.Stage.OBJECTS_RESTORING: {
        RestoreOperation.Stage.VALIDATING,
        RestoreOperation.Stage.ROLLING_BACK,
    },
    RestoreOperation.Stage.VALIDATING: {
        RestoreOperation.Stage.COMPLETED,
        RestoreOperation.Stage.RESTORED_QUARANTINED,
        RestoreOperation.Stage.ROLLING_BACK,
    },
    RestoreOperation.Stage.ROLLING_BACK: {RestoreOperation.Stage.FAILED},
}


@transaction.atomic
def request_restore(actor, archive, kind):
    if archive.scope != BackupArchive.Scope.DEPLOYMENT:
        raise ValidationError("Only full-deployment archives can be restored by Phase 5A.")
    if isinstance(archive, BackupArchive):
        archive = BackupArchive.objects.select_for_update().get(pk=archive.pk)
    manifest = archive.manifest
    try:
        kind_of_manifest = manifest_kind(manifest)
        if kind_of_manifest == "compound":
            raise ValidationError(COMPOUND_UNSUPPORTED)
        if kind_of_manifest == "full":
            verify_signed_manifest(manifest)
            if manifest["archive_id"] != str(archive.pk):
                raise ValidationError("The signed manifest does not match the registered archive.")
    except BackupBuildError as exc:
        raise ValidationError(str(exc)) from exc
    if (
        archive.status != BackupArchive.Status.AVAILABLE
        or archive.expires_at is None
        or archive.expires_at <= timezone.now()
    ):
        raise ValidationError("The selected archive is not available.")
    state = _locked_state()
    if state.mode != DeploymentRecoveryState.Mode.NORMAL:
        raise ValidationError("A restore cannot be requested while recovery is already active.")
    if RestoreOperation.objects.exclude(
        stage__in=(
            RestoreOperation.Stage.COMPLETED, RestoreOperation.Stage.RESTORED_QUARANTINED,
            RestoreOperation.Stage.FAILED, RestoreOperation.Stage.ABORTED,
        )
    ).exists():
        raise ValidationError("Another restore is already active.")
    restore = RestoreOperation.objects.create(
        archive=archive,
        kind=kind,
        requested_by=actor,
        requested_by_username_snapshot=actor.username,
    )
    audit.record(actor, "backup.restore_requested", target=restore, meta={"kind": kind})
    return restore


@transaction.atomic
def claim_restore(restore_id):
    restore = RestoreOperation.objects.select_for_update().get(pk=restore_id)
    if restore.stage != RestoreOperation.Stage.REQUESTED:
        return None
    restore.stage = RestoreOperation.Stage.CLAIMED
    restore.fencing_token = uuid.uuid4()
    restore.supervisor_heartbeat_at = timezone.now()
    restore.save()
    _audit_stage(restore, RestoreOperation.Stage.REQUESTED)
    return restore


@transaction.atomic
def prepare_restore_resume(restore_id, error=""):
    """Rewind only stages whose table declares that no destructive effect exists."""
    restore = RestoreOperation.objects.select_for_update().get(pk=restore_id)
    if restore.stage not in {
        RestoreOperation.Stage.CLAIMED,
        RestoreOperation.Stage.PREFLIGHT,
        RestoreOperation.Stage.QUIESCED,
    }:
        return False
    if restore.stage == RestoreOperation.Stage.QUIESCED:
        # A failed controller cannot replace an explicit durable operator abort.
        return False
    restore.error_detail = str(error)[:500]
    restore.supervisor_heartbeat_at = timezone.now()
    restore.save()
    audit.record(None, "backup.restore_paused", target=restore, meta={"stage": restore.stage})
    return True


@transaction.atomic
def set_stage(restore_id, stage, *, error=""):
    restore = RestoreOperation.objects.select_for_update().get(pk=restore_id)
    allowed = ALLOWED_STAGE_TRANSITIONS.get(restore.stage, set())
    if stage == RestoreOperation.Stage.FAILED and restore.stage not in {
        RestoreOperation.Stage.COMPLETED,
        RestoreOperation.Stage.RESTORED_QUARANTINED,
        RestoreOperation.Stage.ABORTED,
    }:
        allowed = {*allowed, RestoreOperation.Stage.FAILED}
    if stage not in allowed:
        raise ValidationError(
            f"Restore stage cannot move from {restore.stage} to {stage}."
        )
    returning_to_normal = (
        stage == RestoreOperation.Stage.COMPLETED
        and restore.kind == RestoreOperation.Kind.ROLLBACK_IN_PLACE
    )
    if returning_to_normal:
        # Persists every makerspace's custody state in deterministic order.
        custody = validate_deployment_custody()
        if custody.zero_recipient_off_makerspace_ids:
            # Deliberately NOT fatal -- same reasoning as the validating-stage check in
            # restore_control_records: zero recipients is an explicitly supported state
            # after a compromise, so blocking the return to normal would strand the
            # whole deployment with no repair path (quarantine exposes no recipient
            # management). Fail closed on the BUILD side, where `selection_for` already
            # refuses to encrypt to nobody -- never on recovery.
            logger.error(
                "restore_normal_with_zero_recipient_self_governed_makerspaces",
                extra={
                    "makerspace_ids": list(custody.zero_recipient_off_makerspace_ids)
                },
            )
    previous = restore.stage
    restore.stage = stage
    restore.supervisor_heartbeat_at = timezone.now()
    restore.error_detail = str(error)[:500]
    if stage in {RestoreOperation.Stage.COMPLETED, RestoreOperation.Stage.FAILED, RestoreOperation.Stage.ABORTED}:
        restore.completed_at = timezone.now()
    restore.save()
    _audit_stage(restore, previous)
    if returning_to_normal:
        state = _locked_state()
        from apps.makerspaces.purge_receipt_recovery import invalidate_restored_receipts

        invalidate_restored_receipts()
        state.mode = DeploymentRecoveryState.Mode.NORMAL
        state.active_restore = None
        state.save(update_fields=("mode", "active_restore", "updated_at"))
        audit.record(
            restore.requested_by,
            "backup.restore_completed",
            target=restore,
            meta={"archive_custody_below_floor": custody.below_floor_count},
        )
    return restore


@transaction.atomic
def enter_quiescence(restore_id):
    restore = RestoreOperation.objects.select_for_update().get(pk=restore_id)
    if restore.stage != RestoreOperation.Stage.PREFLIGHT:
        raise ValidationError("Only a preflighted restore can enter quiescence.")
    restore.stage = RestoreOperation.Stage.QUIESCED
    restore.decision = RestoreOperation.Decision.PENDING
    restore.save()
    state = _locked_state()
    state.mode = DeploymentRecoveryState.Mode.QUIESCED
    state.active_restore = restore
    state.save(update_fields=("mode", "active_restore", "updated_at"))
    _audit_stage(restore, RestoreOperation.Stage.PREFLIGHT)
    return restore


def _audit_stage(restore, previous):
    audit.record(
        None, "backup.restore_stage_changed", target=restore,
        meta={"before": previous, "after": restore.stage},
    )

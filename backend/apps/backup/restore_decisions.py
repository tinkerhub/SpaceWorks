"""Durable decision and diff recording while the deployment is quiesced."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.backup.models import DeploymentRecoveryState, RestoreOperation


def record_restore_diff(restore_id, report, *, using="default"):
    # The host compares under a read-only snapshot on `default`. Its control
    # connection records the report and audit together while that snapshot lives.
    with transaction.atomic(using=using):
        restore = RestoreOperation.objects.using(using).select_for_update().get(pk=restore_id)
        state = _locked_state(using=using)
        if (
            restore.stage != RestoreOperation.Stage.QUIESCED
            or state.mode != DeploymentRecoveryState.Mode.QUIESCED
            or state.active_restore_id != restore.pk
        ):
            raise ValidationError("Restore diff can only be recorded while writers are quiesced.")
        if restore.decision != RestoreOperation.Decision.PENDING:
            return restore
        previous = restore.decision_deadline_at
        restore.restore_diff = report
        restore.decision_deadline_at = timezone.now() + timedelta(
            seconds=settings.BACKUP_DECISION_SECONDS
        )
        restore.save(using=using, update_fields=("restore_diff", "decision_deadline_at", "updated_at"))
        audit.record(
            None, "backup.restore_diff_recorded", target=restore,
            meta={
                "before": previous.isoformat() if previous else None,
                "after": restore.decision_deadline_at.isoformat(),
            },
            using=using,
        )
        return restore

@transaction.atomic
def decide_restore(actor, restore_id, decision):
    restore = RestoreOperation.objects.select_for_update().get(pk=restore_id)
    state = _locked_state()
    now = timezone.now()
    if (restore.stage != RestoreOperation.Stage.QUIESCED
            or state.mode != DeploymentRecoveryState.Mode.QUIESCED
            or state.active_restore_id != restore.pk):
        raise ValidationError("This restore is not awaiting a decision under quiescence.")
    previous = restore.decision
    if previous != RestoreOperation.Decision.PENDING:
        if previous == decision:
            return restore
        raise ValidationError("A decision has already been recorded for this restore.")
    if not restore.decision_deadline_at or restore.decision_deadline_at <= now:
        _abort_locked(restore, state, "The bounded decision window expired.")
        audit.record(
            actor,
            "backup.restore_decision_expired",
            target=restore,
            meta={"destructive_effect": False, "before": previous, "after": restore.decision},
        )
        return restore
    if decision not in {RestoreOperation.Decision.PROCEED, RestoreOperation.Decision.RESET, RestoreOperation.Decision.ABORT}:
        raise ValidationError({"decision": "Choose proceed, reset, or abort."})
    restore.decision = decision
    if decision == RestoreOperation.Decision.ABORT:
        _abort_locked(restore, state, "Aborted by the operator.")
    else:
        restore.save(update_fields=("decision", "updated_at"))
    audit.record(
        actor, "backup.restore_decided", target=restore,
        meta={"decision": decision, "before": previous, "after": restore.decision},
    )
    return restore


def _abort_locked(restore, state, reason):
    restore.decision = RestoreOperation.Decision.ABORT
    restore.stage = RestoreOperation.Stage.ABORTED
    restore.error_detail = reason
    restore.completed_at = timezone.now()
    restore.save()
    state.mode = DeploymentRecoveryState.Mode.NORMAL
    state.active_restore = None
    state.save(update_fields=("mode", "active_restore", "updated_at"))


def _locked_state(*, using="default"):
    rows = DeploymentRecoveryState.objects.using(using)
    rows.get_or_create(pk=1)
    return rows.select_for_update().get(pk=1)


@transaction.atomic
def expire_restore_decision(restore_id):
    """The one automatic abort is before effects, under the same decision locks."""
    restore = RestoreOperation.objects.select_for_update().get(pk=restore_id)
    state = _locked_state()
    if restore.decision == RestoreOperation.Decision.ABORT and restore.stage == RestoreOperation.Stage.ABORTED:
        return restore
    if (
        restore.stage == RestoreOperation.Stage.QUIESCED
        and state.mode == DeploymentRecoveryState.Mode.QUIESCED
        and state.active_restore_id == restore.pk
        and restore.decision in {RestoreOperation.Decision.PROCEED, RestoreOperation.Decision.RESET}
    ):
        return restore
    if (restore.stage != RestoreOperation.Stage.QUIESCED
            or state.mode != DeploymentRecoveryState.Mode.QUIESCED
            or state.active_restore_id != restore.pk
            or restore.decision != RestoreOperation.Decision.PENDING
            or not restore.decision_deadline_at
            or restore.decision_deadline_at > timezone.now()):
        raise ValidationError("A decision timeout cannot abort this restore state.")
    _abort_locked(restore, state, "The bounded decision window expired.")
    audit.record(restore.requested_by, "backup.restore_decision_expired", target=restore,
                 meta={"destructive_effect": False, "before": RestoreOperation.Decision.PENDING,
                       "after": restore.decision})
    return restore

"""Task execution owns publication exclusion through failure cleanup."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models_import_job import TenantImportJob
from .import_boundary import import_job_lock, import_writer
from apps.audit import services as audit


@import_writer
def run_import_job(job_id, *, actor_id, target_identity=None):
    with import_job_lock(job_id) as owned:
        if not owned:
            return TenantImportJob.objects.filter(pk=job_id).first()
        return _execute_import_job(job_id, actor_id=actor_id, target_identity=target_identity)


def _execute_import_job(job_id, *, actor_id, target_identity=None):
    from apps.accounts.models import User
    from .import_finalization import finalize_import_job
    from .insertion_errors import (
        ImportCompletionAuditError,
        ImportPromotionClaimLost,
        ImportPromotionInProgress,
        MaterializationAlreadyCommitted,
    )
    from .materialization import materialize_tenant

    actor = User.objects.get(pk=actor_id)
    from .services_import_job import _require_superadmin

    _require_superadmin(actor)
    job = TenantImportJob.objects.filter(pk=job_id).first()
    if job is None or job.status in TenantImportJob.TERMINAL_STATUSES:
        return job
    if job.status not in {
        TenantImportJob.Status.MATERIALIZING,
        TenantImportJob.Status.FINALIZING,
    }:
        raise ValidationError({"detail": "The import has not been claimed for execution."})

    try:
        if job.status == TenantImportJob.Status.MATERIALIZING:
            from .import_staging import decrypted_archive

            try:
                with decrypted_archive(job.archive_path) as (root, carried):
                    materialize_tenant(
                        root, job, carried, target_identity=target_identity
                    )
            except MaterializationAlreadyCommitted:
                # A concurrent delivery won the database transaction. Its committed
                # FINALIZING state is the authority for the remaining work.
                pass
        job.refresh_from_db()
        job = finalize_import_job(job, actor=actor)
    except ImportPromotionClaimLost:
        # A replacement delivery owns finalization. Its status and objects are
        # authoritative, so this stale worker exits without changing either.
        return TenantImportJob.objects.get(pk=job.pk)
    except ImportPromotionInProgress:
        # A periodic, idempotently leased sweep requeues FINALIZING after this object
        # lease expires. It deliberately excludes jobs with any still-live claim.
        return TenantImportJob.objects.get(pk=job.pk)
    except ImportCompletionAuditError:
        # Completion and its audit entry share one transaction. Keep FINALIZING and
        # its verified objects intact so the scheduled sweep can retry that transaction.
        raise
    except Exception as exc:
        failure_detail = str(exc).strip()[:500] or type(exc).__name__
        failed = record_import_failure(
            job.pk, actor=actor, code="materialization_failed", detail=failure_detail,
            states={TenantImportJob.Status.MATERIALIZING, TenantImportJob.Status.FINALIZING},
        )
        if failed is not None:
            from .object_import import rollback_import_objects

            rollback_job = TenantImportJob.objects.select_related(
                "target_makerspace", "actor"
            ).get(pk=job.pk)
            rollback_import_objects(rollback_job)
        raise
    return job


@transaction.atomic
def record_import_failure(job_id, *, actor, code, detail, states):
    job = TenantImportJob.objects.select_for_update().filter(pk=job_id, status__in=states).first()
    if job is None:
        return None
    previous = job.status
    job.status = TenantImportJob.Status.FAILED
    job.failure_code = code
    job.failure_detail = detail
    job.terminal_at = timezone.now()
    job.save(update_fields=["status", "failure_code", "failure_detail", "terminal_at", "updated_at"])
    audit.record(
        actor, "tenant_migration.import_failed", makerspace=job.target_makerspace, target=job,
        meta={"before": previous, "after": job.status, "failure_code": code},
    )
    return job

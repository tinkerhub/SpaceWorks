"""Bounded retention jobs for tenant-import rows, archives, and object journals."""

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.audit import services as audit
from apps.operations.models import PeriodicTaskRun

from .archive_retention import schedule_import_archive_unlink
from .models_import_job import TenantImportJob
from .models_import_objects import TenantImportObject
from .object_promotion import PROMOTION_LEASE_DURATION


CLEANUP_LEASE_NAME = "tenant-import-expiry-cleanup-work"
CLEANUP_OBJECTS_LEASE_NAME = "tenant-import-object-cleanup-work"
FINALIZATION_SWEEP_LEASE_NAME = "tenant-import-finalization-sweep-work"
CLEANUP_LEASE_DURATION = timedelta(minutes=15)
FINALIZATION_SWEEP_LEASE_DURATION = timedelta(minutes=5)
DEFAULT_CLEANUP_BATCH_SIZE = 100


logger = logging.getLogger(__name__)


from .import_boundary import import_job_lock, import_writer

@import_writer
def cleanup_expired_import_jobs(*, now=None, batch_size=DEFAULT_CLEANUP_BATCH_SIZE):
    """Delete pre-tenant jobs and expire archives retained by terminal target jobs."""
    cleanup_at = now or timezone.now()
    if not _claim_named_cleanup_lease(CLEANUP_LEASE_NAME, cleanup_at):
        return 0

    eligible = TenantImportJob.objects.filter(expires_at__lte=cleanup_at).filter(
        Q(target_makerspace__isnull=True)
        | (Q(status__in=TenantImportJob.TERMINAL_STATUSES) & ~Q(archive_path=""))
    )
    candidates = list(
        eligible
        .order_by("expires_at", "pk")
        .values_list("pk", flat=True)[:batch_size]
    )
    cleaned = 0
    for job_id in candidates:
        with import_job_lock(job_id) as owned:
            if not owned:
                continue
            job = eligible.filter(pk=job_id).first()
            if job is None:
                continue
            # Object-storage cleanup is external I/O and stays outside the deletion transaction.
            if job.target_makerspace_id is None:
                from .object_import import rollback_import_objects

                rollback_import_objects(job)
            cleaned += _expire_import_job(eligible, job_id)
    return cleaned


@transaction.atomic
def _expire_import_job(eligible, job_id):
    job = eligible.select_for_update().filter(pk=job_id).first()
    if job is None:
        return False
    deleting = job.target_makerspace_id is None
    audit.record(
        None, "tenant_migration.import_expired", makerspace=job.target_makerspace, target=job,
        meta={
            "status": job.status,
            "before": {"archive_retained": bool(job.archive_path), "job_retained": True},
            "after": {"archive_retained": False, "job_retained": not deleting},
        },
    )
    if deleting:
        # The post_delete receiver schedules these paths only after this commit.
        job.delete()
    else:
        schedule_import_archive_unlink(job.archive_path, job.pk)
        job.archive_path = ""
        job.save(update_fields=["archive_path", "updated_at"])
    return True


@import_writer
def cleanup_abandoned_import_objects(*, now=None, batch_size=DEFAULT_CLEANUP_BATCH_SIZE):
    """Roll back a bounded batch of failed/abandoned object journals."""
    cleanup_at = now or timezone.now()
    if not _claim_named_cleanup_lease(CLEANUP_OBJECTS_LEASE_NAME, cleanup_at):
        return 0
    job_ids = list(
        TenantImportJob.objects.filter(
            Q(status__in=(TenantImportJob.Status.FAILED, TenantImportJob.Status.ABANDONED))
            | Q(
                expires_at__lte=cleanup_at,
                target_makerspace__lifecycle_state__in=("importing", "aborted"),
            ),
            import_objects__state__in=("staged", "promoted", "verified", "failed"),
        )
        .order_by("updated_at", "pk")
        .values_list("pk", flat=True)
        .distinct()[:batch_size]
    )
    from .object_import import rollback_import_objects

    for job in TenantImportJob.objects.filter(pk__in=job_ids).select_related(
        "target_makerspace", "actor"
    ):
        rollback_import_objects(job)
    return len(job_ids)


@import_writer
def resume_expired_finalizing_import_jobs(
    *, now=None, batch_size=DEFAULT_CLEANUP_BATCH_SIZE
):
    """Requeue FINALIZING jobs only when no object promotion lease is live."""
    sweep_at = now or timezone.now()
    if not _claim_named_cleanup_lease(
        FINALIZATION_SWEEP_LEASE_NAME,
        sweep_at,
        lease_duration=FINALIZATION_SWEEP_LEASE_DURATION,
    ):
        return 0
    live_claims = TenantImportObject.objects.filter(
        job_id=OuterRef("pk"),
        claimed_at__gt=sweep_at - PROMOTION_LEASE_DURATION,
    )
    jobs = list(
        TenantImportJob.objects.filter(
            status=TenantImportJob.Status.FINALIZING,
            actor_id__isnull=False,
        )
        .annotate(has_live_claim=Exists(live_claims))
        .filter(has_live_claim=False)
        .order_by("updated_at", "pk")
        .values("pk", "actor_id")[:batch_size]
    )
    from .tasks import run_import_job_task

    failures = 0
    for job in jobs:
        try:
            run_import_job_task.delay(str(job["pk"]), job["actor_id"])
        except Exception:
            failures += 1
            logger.exception(
                "tenant_import_finalization_recovery_failed",
                extra={"tenant_import_job_id": str(job["pk"])},
            )
    if failures:
        logger.error(
            "tenant_import_finalization_recovery_batch_failed",
            extra={"candidate_count": len(jobs), "failure_count": failures},
        )
    return len(jobs)


@transaction.atomic
def _claim_named_cleanup_lease(name, now, *, lease_duration=CLEANUP_LEASE_DURATION):
    row, created = PeriodicTaskRun.objects.select_for_update().get_or_create(
        name=name,
        defaults={"last_run_at": now},
    )
    if not created and now - row.last_run_at < lease_duration:
        return False
    if not created:
        row.last_run_at = now
        row.save(update_fields=("last_run_at",))
    return True

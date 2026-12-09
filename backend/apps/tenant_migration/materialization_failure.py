"""Failure classification and cleanup for tenant materialization."""

from apps.encryption.cache import dek_cache

from .import_execution import record_import_failure
from .insertion_errors import (
    ImportCompletionAuditError,
    ImportPromotionClaimLost,
    ImportPromotionInProgress,
    MaterializationAlreadyCommitted,
)
from .models_import_job import TenantImportJob
from .object_import import rollback_import_objects


_NON_CLEANUP_FAILURES = (
    ImportCompletionAuditError,
    ImportPromotionClaimLost,
    ImportPromotionInProgress,
    MaterializationAlreadyCommitted,
)


def handle_materialization_failure(*, job, target, error):
    """Clean owned partial work, or preserve work owned by another execution."""
    if isinstance(error, _NON_CLEANUP_FAILURES):
        return

    failed = record_import_failure(
        job.pk, actor=job.actor, code="materialization_failed",
        detail=str(error).strip()[:500] or type(error).__name__,
        states={TenantImportJob.Status.MATERIALIZING, TenantImportJob.Status.FINALIZING},
    )
    if failed is None:
        # A replacement that completed the import owns its objects. Other states
        # represent an ordinary failure and must preserve the original error.
        if TenantImportJob.objects.filter(
            pk=job.pk, status=TenantImportJob.Status.COMPLETED
        ).exists():
            raise ImportPromotionClaimLost(
                "The import execution was superseded before failure cleanup."
            ) from error
        return

    if target is not None:
        dek_cache.invalidate(target.pk)
    rollback_import_objects(failed)

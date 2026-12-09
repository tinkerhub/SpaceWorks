"""Short transactional lifecycle operations around the long-running export."""

import hashlib
import hmac
import logging
import os
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.data_export import storage
from apps.data_export.lifecycle import (
    _claim_job,
    _fail_job,
    _finalize_job,
    fail_dispatch,
)
from apps.data_export.models import DataExportJob
from apps.data_export.source_boundary import gated_job
from apps.data_export.runner import (
    ExportDeadlineExceeded,
    ExportIntegrityError,
    build_archive,
)
from apps.data_export.types import Fidelity
from apps.makerspaces import limits
from apps.makerspaces.models import Makerspace

logger = logging.getLogger(__name__)


class DownloadTokenError(RuntimeError):
    pass


def create_export_job(actor, makerspace):
    """Serialize the quota check and creation on the tenant row lock."""
    now = timezone.now()
    job_id = uuid.uuid4()
    with transaction.atomic():
        locked = Makerspace.objects.select_for_update().get(pk=makerspace.pk)
        limits.check_quota(locked, "data_exports", adding=1)
        job = DataExportJob.objects.create(
            id=job_id,
            makerspace=locked,
            requested_by=actor,
            fidelity=Fidelity.REDACTED.value,
            object_key=f"data-exports/{locked.pk}/{job_id}.zip",
            expires_at=now + timedelta(seconds=settings.DATA_EXPORT_RETENTION_SECONDS),
        )
        audit.record(
            actor,
            "data_export.requested",
            makerspace=locked,
            target=job,
            meta={
                "fidelity": Fidelity.REDACTED.value,
                **_row_count_meta(job),
            },
        )
    return job


@gated_job
def run_export_job(job_id):
    job = _claim_job(job_id)
    if job is None:
        return None
    tempdir = None
    try:
        zip_path, manifest, tempdir = build_archive(job)
        size = os.path.getsize(zip_path)
        storage.upload_archive(job.object_key, zip_path)
        _finalize_job(job.pk, manifest, size)
    except ExportDeadlineExceeded as exc:
        _fail_job(
            job,
            DataExportJob.FailureCode.DEADLINE_EXCEEDED,
            str(exc),
            {
                "deadline": {"outcome": "exhausted", "seconds": settings.DATA_EXPORT_DEADLINE_SECONDS},
                "last_dataset": exc.dataset,
                "rows_completed": exc.rows_completed,
            },
        )
    except ExportIntegrityError as exc:
        _fail_job(job, DataExportJob.FailureCode.INTEGRITY_ERROR, str(exc))
    except ValidationError as exc:
        _fail_job(job, DataExportJob.FailureCode.QUOTA_EXCEEDED, str(exc))
    except storage.ExportStorageError as exc:
        _fail_job(job, DataExportJob.FailureCode.STORAGE_ERROR, str(exc))
    except Exception as exc:  # Worker boundary: persist a typed terminal outcome.
        logger.exception(
            "data_export_failed",
            extra={"job_id": str(job.pk), "makerspace_id": job.makerspace_id},
        )
        _fail_job(
            job,
            DataExportJob.FailureCode.INTERNAL_ERROR,
            "The export failed unexpectedly.",
        )
    finally:
        if tempdir is not None:
            tempdir.cleanup()
    return DataExportJob.objects.filter(pk=job_id).first()


def issue_download_token(job, actor):
    raw = secrets.token_urlsafe(32)
    with transaction.atomic():
        locked = DataExportJob.objects.select_for_update().select_related("makerspace").get(pk=job.pk)
        now = timezone.now()
        if locked.status != DataExportJob.Status.AVAILABLE or locked.expires_at <= now:
            raise ValidationError({"detail": "This export is not available for download."})
        locked.download_token_digest = _token_digest(raw)
        locked.download_token_expires_at = min(
            locked.expires_at,
            now + timedelta(seconds=settings.DATA_EXPORT_DOWNLOAD_TTL_SECONDS),
        )
        locked.download_token_consumed_at = None
        locked.download_issued_to = actor
        locked.save(update_fields=(
            "download_token_digest", "download_token_expires_at",
            "download_token_consumed_at", "download_issued_to", "updated_at",
        ))
        meta = _row_count_meta(locked)
        meta["expires_at"] = locked.download_token_expires_at.isoformat()
        if locked.fidelity == Fidelity.PORTABLE.value:
            try:
                format_version = locked.migration_export.format_version
            except ObjectDoesNotExist:
                format_version = 0
            meta.update(
                export_id=str(locked.pk),
                format_version=format_version,
            )
        audit.record(
            actor, "data_export.download_url_issued", makerspace=locked.makerspace,
            target=locked, meta=meta,
        )
    return raw, locked.download_token_expires_at


def download_candidate(job_id, raw_token, *, lock=False):
    rows = DataExportJob.objects.select_related("makerspace")
    if lock:
        rows = rows.select_for_update(of=("self",))
    job = rows.filter(pk=job_id).first()
    now = timezone.now()
    valid = bool(
        job and job.status == DataExportJob.Status.AVAILABLE
        and job.expires_at > now
        and job.download_token_digest
        and job.download_token_consumed_at is None
        and job.download_token_expires_at and job.download_token_expires_at > now
        and hmac.compare_digest(job.download_token_digest, _token_digest(raw_token))
    )
    if not valid:
        raise DownloadTokenError("The download link is invalid, expired, or already used.")
    return job


@transaction.atomic
def consume_download_token(job_id, raw_token):
    from apps.tenant_migration.gate_runtime import assert_write_allowed

    candidate = download_candidate(job_id, raw_token)
    assert_write_allowed(candidate.makerspace_id)
    job = download_candidate(job_id, raw_token, lock=True)
    job.download_token_consumed_at = timezone.now()
    job.save(update_fields=("download_token_consumed_at", "updated_at"))
    meta = _row_count_meta(job)
    meta.update(issuer_id=job.download_issued_to_id, expires_at=job.download_token_expires_at.isoformat())
    if job.fidelity == Fidelity.PORTABLE.value:
        try:
            format_version = job.migration_export.format_version
        except ObjectDoesNotExist:
            format_version = 0
        meta.update(export_id=str(job.pk), format_version=format_version)
    audit.record(None, "data_export.download_claimed", makerspace=job.makerspace, target=job, meta=meta)
    return job


def open_download(job_id, raw_token):
    from apps.tenant_migration.gate_runtime import boundary_tenant_write

    candidate = download_candidate(job_id, raw_token)
    with boundary_tenant_write(candidate.makerspace_id):
        try:
            body = storage.open_archive(candidate.object_key)
        except storage.ExportStorageError:
            audit.record(
                None, "data_export.download_open_failed", makerspace=candidate.makerspace,
                target=candidate, meta={"expires_at": candidate.download_token_expires_at.isoformat()},
            )
            raise
        try:
            job = consume_download_token(job_id, raw_token)
        except Exception:
            body.close()
            raise
    return job, body


def invalidate_download_tokens_after_restore():
    """Restore hook: copied bearer digests must never remain usable."""
    return DataExportJob.objects.exclude(download_token_digest="").update(
        download_token_digest="",
        download_token_expires_at=None,
        download_token_consumed_at=None,
        download_issued_to=None,
    )


def _token_digest(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _row_count_meta(job):
    manifest = job.manifest or {}
    return {
        "row_counts": manifest.get("row_counts", {}),
        "total_rows": manifest.get("total_rows", 0),
    }

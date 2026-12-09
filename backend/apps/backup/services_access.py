"""Download-token and retained-byte lifecycle for completed archives."""

import hashlib
import hmac
import secrets
from contextlib import nullcontext
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.backup import storage
from apps.backup.artifact_ledger import mark_managed_bytes_deleted
from apps.backup.models import BackupArchive, BackupArtifactLedger, RestoreOperation
from apps.data_export.object_lock import export_object_lock


class DownloadTokenError(RuntimeError):
    pass


@transaction.atomic
def issue_download_token(archive, actor):
    locked = BackupArchive.objects.select_for_update().get(pk=archive.pk)
    if (
        locked.status != BackupArchive.Status.AVAILABLE
        or locked.expires_at is None
        or locked.expires_at <= timezone.now()
    ):
        raise ValidationError("This backup archive is not available for download.")
    raw = secrets.token_urlsafe(32)
    locked.download_token_digest = hashlib.sha256(raw.encode()).hexdigest()
    locked.download_token_expires_at = timezone.now() + timedelta(
        seconds=settings.BACKUP_DOWNLOAD_TTL_SECONDS
    )
    locked.download_token_expires_at = min(locked.expires_at, locked.download_token_expires_at)
    locked.download_token_consumed_at = None
    locked.save(update_fields=(
        "download_token_digest", "download_token_expires_at",
        "download_token_consumed_at", "updated_at",
    ))
    audit.record(
        actor, "backup.download_url_issued", makerspace=locked.makerspace,
        target=locked, meta={
            "archives_outside_purge_guarantee": True,
            "expires_at": locked.download_token_expires_at.isoformat(),
        },
    )
    return raw, locked.download_token_expires_at


def _download_candidate(archive_id, raw, *, lock=False):
    rows = BackupArchive.objects.all()
    if lock:
        rows = rows.select_for_update()
    archive = rows.filter(pk=archive_id).first()
    now = timezone.now()
    expected = hashlib.sha256(raw.encode()).hexdigest()
    valid = bool(
        archive
        and archive.status == BackupArchive.Status.AVAILABLE
        and archive.expires_at
        and archive.expires_at > now
        and archive.download_token_digest and archive.download_token_consumed_at is None
        and archive.download_token_expires_at and archive.download_token_expires_at > now
        and hmac.compare_digest(archive.download_token_digest, expected)
    )
    if not valid:
        raise DownloadTokenError("The backup download is invalid, expired, or already used.")
    return archive


@transaction.atomic
def consume_download_token(archive_id, raw):
    from apps.tenant_migration.gate_runtime import assert_write_allowed

    candidate = _download_candidate(archive_id, raw)
    if candidate.makerspace_id is not None:
        assert_write_allowed(candidate.makerspace_id)
    archive = _download_candidate(archive_id, raw, lock=True)
    archive.download_token_consumed_at = timezone.now()
    archive.save(update_fields=("download_token_consumed_at", "updated_at"))
    audit.record(
        None, "backup.download_claimed", makerspace=archive.makerspace, target=archive,
        meta={"expires_at": archive.download_token_expires_at.isoformat()},
    )
    return archive


def open_download(archive_id, raw):
    from apps.tenant_migration.gate_runtime import boundary_tenant_write

    candidate = _download_candidate(archive_id, raw)
    boundary = boundary_tenant_write(candidate.makerspace_id) if candidate.makerspace_id else nullcontext()
    with boundary:
        try:
            body = storage.open_archive(candidate.object_key)
        except storage.BackupStorageError:
            audit.record(
                None, "backup.download_open_failed", makerspace=candidate.makerspace,
                target=candidate, meta={"expires_at": candidate.download_token_expires_at.isoformat()},
            )
            raise
        try:
            archive = consume_download_token(archive_id, raw)
        except Exception:
            body.close()
            raise
    return archive, body


_ACTIVE_RESTORE_STAGES = set(RestoreOperation.Stage) - {
    RestoreOperation.Stage.COMPLETED, RestoreOperation.Stage.RESTORED_QUARANTINED,
    RestoreOperation.Stage.FAILED, RestoreOperation.Stage.ABORTED,
}


def purge_expired_archives(limit=100):
    eligible = BackupArchive.objects.filter(
        expires_at__lte=timezone.now(), status=BackupArchive.Status.AVAILABLE,
    ).exclude(restores__stage__in=_ACTIVE_RESTORE_STAGES)
    deleted = 0
    for archive_id in list(eligible.order_by("pk").values_list("pk", flat=True)[:limit]):
        with export_object_lock(f"backup-retention:{archive_id}", blocking=False) as owned:
            if not owned:
                continue
            archive = _expired_archive_candidate(archive_id)
            if archive is not None and storage.delete_archive(archive.object_key):
                deleted += _settle_archive_expiry(archive_id)
    return deleted


@transaction.atomic
def _expired_archive_candidate(archive_id):
    archive = BackupArchive.objects.select_for_update().filter(
        pk=archive_id, status=BackupArchive.Status.AVAILABLE, expires_at__lte=timezone.now(),
    ).first()
    # Restore admission takes the same row lock and rechecks archive expiry.
    if archive is not None and not archive.restores.filter(stage__in=_ACTIVE_RESTORE_STAGES).exists():
        return archive
    return None


@transaction.atomic
def _settle_archive_expiry(archive_id):
    archive = BackupArchive.objects.select_for_update().filter(
        pk=archive_id, status=BackupArchive.Status.AVAILABLE,
    ).first()
    if archive is None:
        return False
    ledger = BackupArtifactLedger.objects.filter(pk=archive.pk).first()
    if ledger and ledger.state in {
        BackupArtifactLedger.State.AVAILABLE,
        BackupArtifactLedger.State.SUPERSEDED,
    }:
        mark_managed_bytes_deleted(ledger.artifact_id)
    audit.record(
        None, "backup.archive_expired", makerspace=archive.makerspace, target=archive,
        meta={
            "before": {"status": archive.status, "size_bytes": archive.size_bytes},
            "after": {"status": BackupArchive.Status.EXPIRED, "size_bytes": 0},
        },
    )
    if archive.restores.exists():
        archive.status = BackupArchive.Status.EXPIRED
        archive.size_bytes = 0
        archive.download_token_digest = ""
        archive.download_token_expires_at = None
        archive.save(update_fields=(
            "status", "size_bytes", "download_token_digest",
            "download_token_expires_at", "updated_at",
        ))
    else:
        archive.delete()
    return True

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.backup import restore_services, services_access, storage
from apps.backup.models import BackupArchive, RestoreOperation
from apps.data_export.object_lock import export_object_lock
from tests.backup.test_archive_api import authenticated, manager_for
from tests.return_helpers import make_space
from tests.tenant_migration.source_gate_helpers import close_gate


@pytest.mark.django_db
def test_tenant_backup_open_failure_can_retry_and_source_freeze_refuses_valid_token(monkeypatch):
    space = make_space("backup-bearer-audit")
    manager = manager_for(space, "backup-bearer-audit-manager")
    close_gate(make_space("unrelated-frozen-backup"), manager)
    archive = BackupArchive.objects.create(
        scope=BackupArchive.Scope.MAKERSPACE, status=BackupArchive.Status.AVAILABLE,
        makerspace=space, superadmin_access_at_decision=True,
        expires_at=timezone.now() + timedelta(days=1), object_key="archive/backup-bearer-audit",
    )
    raw, expiry = services_access.issue_download_token(archive, manager)
    url = reverse("backup-archive-download", args=[archive.pk, raw])
    failed_open = Mock(side_effect=storage.BackupStorageError("Storage unavailable"))
    monkeypatch.setattr(storage, "open_archive", failed_open)
    client = APIClient()

    failed = client.get(url)
    assert failed.status_code == 404
    assert failed.data == {"detail": "The backup download is unavailable."}
    archive.refresh_from_db()
    assert archive.download_token_consumed_at is None
    assert AuditLog.objects.get(action="backup.download_open_failed").meta == {
        "expires_at": expiry.isoformat(),
    }
    gate = close_gate(space, manager)
    invalid = reverse("backup-archive-download", args=[archive.pk, "invalid"])
    assert client.get(invalid).status_code == 404
    locked = client.get(url)
    assert locked.status_code == 423
    assert locked.json()["code"] == "tenant_migration_quiesced"
    failed_open.assert_called_once_with(archive.object_key)
    gate.delete()

    body = SimpleNamespace(iter_chunks=lambda: iter([b"archive"]))
    monkeypatch.setattr(storage, "open_archive", lambda _key: body)
    download = client.get(url)
    assert download.status_code == 200
    assert download["Content-Disposition"] == f'attachment; filename="spaceworks-makerspace-{archive.pk}.tar.age"'
    assert b"".join(download.streaming_content) == b"archive"
    assert client.get(url).status_code == 404
    issued = AuditLog.objects.get(action="backup.download_url_issued")
    claim = AuditLog.objects.get(action="backup.download_claimed")
    assert issued.actor_id == manager.pk
    assert claim.actor_id is None
    assert claim.meta["expires_at"] == issued.meta["expires_at"]


@pytest.mark.django_db(transaction=True)
def test_archive_expiry_waits_for_exclusive_claim_and_audits_once(monkeypatch):
    archive = BackupArchive.objects.create(
        scope=BackupArchive.Scope.DEPLOYMENT, status=BackupArchive.Status.AVAILABLE,
        expires_at=timezone.now() - timedelta(minutes=1), size_bytes=128,
        object_key="archive/expiry-audit",
    )
    remove = Mock(return_value=True)
    monkeypatch.setattr(storage, "delete_archive", remove)
    with export_object_lock(f"backup-retention:{archive.pk}"):
        assert services_access.purge_expired_archives() == 0
    remove.assert_not_called()
    assert services_access.purge_expired_archives() == 1
    assert services_access.purge_expired_archives() == 0
    remove.assert_called_once_with(archive.object_key)
    event = AuditLog.objects.get(action="backup.archive_expired", target_id=str(archive.pk))
    assert event.meta["before"]["size_bytes"] == 128
    assert event.meta["after"]["size_bytes"] == 0


@pytest.mark.parametrize("versioned", [False, True])
def test_staging_prefix_delete_refuses_provider_item_errors(monkeypatch, versioned):
    s3 = Mock()
    s3.list_object_versions.return_value = {
        "Versions": [{"Key": "staging/key", "VersionId": "version"}] if versioned else [],
    }
    s3.list_objects_v2.return_value = {"Contents": [{"Key": "staging/key"}]}
    s3.delete_objects.return_value = {"Errors": [{"Key": "staging/key", "Code": "AccessDenied"}]}
    monkeypatch.setattr(storage, "client", lambda: s3)

    assert storage.delete_archive_prefix("staging/") is False
    s3.delete_objects.assert_called_once()


@pytest.mark.django_db
def test_restore_decision_is_immutable_once_the_host_can_observe_it():
    actor = User.objects.create_superuser(username="restore-audit-root")
    archive = BackupArchive.objects.create(
        scope=BackupArchive.Scope.DEPLOYMENT, object_key="archive/restore-audit",
    )
    restore = RestoreOperation.objects.create(
        archive=archive, requested_by=actor, kind=RestoreOperation.Kind.ROLLBACK_IN_PLACE,
        stage=RestoreOperation.Stage.PREFLIGHT,
    )
    restore_services.enter_quiescence(restore.pk)
    restore_services.record_restore_diff(restore.pk, {"sensitive": "Never copy to audit"})
    restore_services.decide_restore(actor, restore.pk, RestoreOperation.Decision.PROCEED)
    restore_services.decide_restore(actor, restore.pk, RestoreOperation.Decision.PROCEED)
    with pytest.raises(ValidationError, match="already been recorded"):
        restore_services.decide_restore(actor, restore.pk, RestoreOperation.Decision.RESET)
    event = AuditLog.objects.get(action="backup.restore_decided")
    assert event.meta["before"] == RestoreOperation.Decision.PENDING
    assert event.meta["after"] == RestoreOperation.Decision.PROCEED
    assert AuditLog.objects.filter(action="backup.restore_stage_changed", target_id=str(restore.pk)).exists()
    assert AuditLog.objects.filter(action="backup.restore_diff_recorded", target_id=str(restore.pk)).exists()


@pytest.mark.django_db
def test_backup_settings_patch_records_serialized_before_and_after():
    actor = User.objects.create_superuser(username="backup-settings-audit")
    url = "/api/v1/admin/platform/backup-settings"
    response = authenticated(actor).patch(url, {"retention_days": 45}, format="json")
    assert response.status_code == 200, response.data
    event = AuditLog.objects.get(action="backup.settings_updated")
    assert event.actor_id == actor.pk
    assert event.meta == {"before": {"retention_days": 30}, "after": {"retention_days": 45}}


@pytest.mark.django_db
def test_privileged_rollback_command_records_provider_outcome_without_raw_error(monkeypatch):
    archive = BackupArchive.objects.create(
        scope=BackupArchive.Scope.DEPLOYMENT, object_key="archive/rollback-audit",
    )
    restore = RestoreOperation.objects.create(archive=archive, kind=RestoreOperation.Kind.ROLLBACK_IN_PLACE)
    rollback = Mock(side_effect=[RuntimeError("Private provider output"), None])
    monkeypatch.setattr("apps.backup.management.commands.backup_control.rollback_objects", rollback)

    with pytest.raises(RuntimeError, match="Private provider output"):
        call_command("backup_control", "rollback-objects", str(restore.pk))
    call_command("backup_control", "rollback-objects", str(restore.pk))

    entries = AuditLog.objects.filter(
        action="backup.restore_rollback_attempted", target_id=str(restore.pk),
    ).order_by("pk")
    assert list(entries.values_list("meta", flat=True)) == [
        {"outcome": "failed"}, {"outcome": "completed"},
    ]

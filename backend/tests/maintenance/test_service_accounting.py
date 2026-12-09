from hashlib import sha256
from io import StringIO
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.db import DatabaseError
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.evidence.models import EvidencePhoto
from apps.evidence.storage import StorageUnavailable
from apps.makerspaces.models import Makerspace
from apps.maintenance import services, storage
from apps.maintenance.models import MaintenanceLog, MaintenanceLogDocument
from apps.tenant_migration.models import TenantImportJob, TenantImportObject
from tests.atomic_publication.store import Store
from tests.document_safety.helpers import jwt_client
from tests.maintenance.helpers import make_machine_setup
from tests.return_helpers import authenticated_client, make_space


pytestmark = pytest.mark.django_db(transaction=True)


def test_finalize_and_delete_charge_exact_validated_size(monkeypatch):
    space, manager, machine, _ = make_machine_setup("maintenance-accounting")
    log = MaintenanceLog.objects.create(
        machine=machine, performed_by=manager, summary="Ready",
    )
    key = f"machines/{machine.makerspace_id}/{machine.id}/logs/file.pdf"
    Makerspace.objects.filter(pk=space.pk).update(storage_bytes_used=321)
    add_storage = Mock(return_value=True)
    delete_object = Mock(side_effect=[False, True])
    monkeypatch.setattr("apps.maintenance.services_documents.current_context", lambda: context)
    context = (str(uuid4()), "f" * 64)
    monkeypatch.setattr("apps.maintenance.services_documents.limits.is_self_host", lambda: False)
    free_storage = Mock()
    monkeypatch.setattr(
        "apps.maintenance.storage.prepare_upload",
        lambda key: SimpleNamespace(size=321, content_type="application/pdf"),
    )
    monkeypatch.setattr("apps.maintenance.storage.delete_object", delete_object)
    monkeypatch.setattr("apps.maintenance.storage.cleanup_upload", Mock())
    monkeypatch.setattr("apps.maintenance.services_documents.limits.add_storage", add_storage)
    monkeypatch.setattr("apps.maintenance.services_documents.limits.free_storage", free_storage)

    document = services.finalize_log_document(
        log, actor=manager, object_key=key,
    )
    assert document.size_bytes == 321
    add_storage.assert_called_once_with(machine.makerspace, 321, no_key=True)

    with pytest.raises(StorageUnavailable):
        services.delete_log_document(document, actor=manager)
    document.refresh_from_db()
    assert document.delete_requested is True
    assert not free_storage.called
    services.delete_log_document(document, actor=manager)
    free_storage.assert_called_once_with(machine.makerspace, 321)
    assert delete_object.call_count == 2
    event = AuditLog.objects.get(action="maintenance.document_quota_released")
    assert event.meta["before"]["storage_bytes_used"] == 321
    assert event.meta["after"]["storage_bytes_used"] == 0
    assert MaintenanceLog.objects.filter(pk=log.pk).exists()
    assert not MaintenanceLogDocument.objects.filter(pk=document.pk).exists()


def test_quota_failure_retains_prepared_final_and_creates_no_metadata(monkeypatch):
    _, manager, machine, _ = make_machine_setup("maintenance-quota")
    log = MaintenanceLog.objects.create(machine=machine, summary="Ready")
    key = f"machines/{machine.makerspace_id}/{machine.id}/logs/file.pdf"
    store = Store()
    store.seed(storage.staging_key(key), b"%PDF-ready", "application/pdf")
    monkeypatch.setattr(storage, "_client", lambda: store)
    monkeypatch.setattr(
        "apps.maintenance.services_documents.limits.add_storage",
        Mock(side_effect=ValidationError({"limit": "full"})),
    )
    with pytest.raises(ValidationError):
        services.finalize_log_document(log, actor=manager, object_key=key)
    assert store.objects[key][0] == b"%PDF-ready"
    assert not MaintenanceLogDocument.objects.exists()


@pytest.mark.parametrize("owner", ["completed-import", "foreign-evidence"])
def test_delete_unlinks_shared_document_without_releasing_bytes_or_quota(owner, monkeypatch, settings):
    settings.PLATFORM_DOMAIN_SUFFIX = ".managed.example.test"
    settings.INFRA_HOSTS = {*settings.INFRA_HOSTS, "testserver"}
    settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "testserver"]
    space, manager, machine, _ = make_machine_setup(f"maintenance-shared-{owner}")
    space.resource_limit_overrides = {"storage": 1000}
    space.save(update_fields=["resource_limit_overrides"])
    log = MaintenanceLog.objects.create(machine=machine, performed_by=manager, summary="Ready")
    store = Store()
    monkeypatch.setattr(storage, "_client", lambda: store)
    body = b"%PDF-retained"
    if owner == "completed-import":
        now = timezone.now()
        job = TenantImportJob.objects.create(
            target_makerspace=space, actor=manager, source_archive_digest="a" * 64,
            status=TenantImportJob.Status.COMPLETED, terminal_at=now,
            expires_at=now + timezone.timedelta(days=1),
        )
        key = f"migrated-objects/{job.pk}/retained"
        survivor = TenantImportObject.objects.create(
            job=job, bucket_kind=TenantImportObject.BucketKind.PRIVATE,
            source_key="machine/source/log.pdf", target_key=key,
            staging_key=f"tenant-imports/{job.pk}/staging", size=len(body),
            sha256=sha256(body).hexdigest(), state=TenantImportObject.State.VERIFIED,
            content_type="application/pdf", quota_charged_at=now,
        )
        store.seed(key, body)
        Makerspace.objects.filter(pk=space.pk).update(storage_bytes_used=len(body))
        document = MaintenanceLogDocument.objects.create(log=log, object_key=key, size_bytes=len(body))
        # Other verified journal-only targets do not inherit maintenance billing.
        other_key = f"migrated-objects/{job.pk}/other"
        TenantImportObject.objects.create(
            job=job, bucket_kind=TenantImportObject.BucketKind.PRIVATE,
            source_key="evidence/expired.pdf", target_key=other_key,
            staging_key=f"tenant-imports/{job.pk}/other", size=99,
            sha256=sha256(b"x" * 99).hexdigest(), state=TenantImportObject.State.VERIFIED,
            quota_charged_at=now,
        )
        store.seed(other_key, b"x" * 99)
    else:
        key = storage.log_document_object_key(space.pk, machine.pk, "pdf")
        store.seed(storage.staging_key(key), body)
        context = (str(uuid4()), "f" * 64)
        monkeypatch.setattr("apps.maintenance.services_documents.current_context", lambda: context)
        document = services.finalize_log_document(log, actor=manager, object_key=key)
        survivor = EvidencePhoto.objects.create(
            makerspace=make_space("maintenance-shared-owner"), uploaded_by=manager,
            evidence_type="issue", object_key=key,
        )
        assert AuditLog.objects.get(action="maintenance.document_added").meta["quota_charged"] is True

    before = StringIO()
    call_command("recompute_storage", space.slug, stdout=before)
    assert f"total={len(body)} bytes" in before.getvalue()
    calls, versions = list(store.calls), store.versions[key].copy()
    client = jwt_client(manager)
    url = reverse("admin-maintenance-log-document-detail", kwargs={"pk": document.pk})
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404

    events = AuditLog.objects.filter(target_type=document._meta.label_lower, target_id=str(document.pk))
    assert events.filter(action="maintenance.document_delete_requested").count() == 1
    deleted = events.get(action="maintenance.document_deleted")
    assert deleted.actor_id == manager.pk and deleted.meta["object_retained"] is True
    assert not events.filter(action="maintenance.document_quota_released").exists()
    assert not MaintenanceLogDocument.objects.filter(pk=document.pk).exists()
    assert MaintenanceLog.objects.filter(pk=log.pk).exists()
    survivor.refresh_from_db()
    if owner == "completed-import":
        assert survivor.target_key == key and survivor.quota_charged_at == now
        assert survivor.job.status == TenantImportJob.Status.COMPLETED
        assert deleted.meta["retained_import_targets"] == [sha256(f"{job.pk}\0{key}".encode()).hexdigest()]
    else:
        assert survivor.object_key == key
        assert "retained_import_targets" not in deleted.meta
    space.refresh_from_db()
    assert space.storage_bytes_used == len(body)
    assert store.calls == calls and store.versions[key] == versions and store.objects[key][0] == body

    after = StringIO()
    call_command("recompute_storage", space.slug, stdout=after)
    # Local completed journals still own their target. Foreign evidence keeps
    # the bytes but is accounted for by its own makerspace's live record.
    expected = len(body) if owner == "completed-import" else 0
    assert f"total={expected} bytes" in after.getvalue()
    space.refresh_from_db()
    assert space.storage_bytes_used == expected
    assert store.calls == calls and store.versions[key] == versions


def test_reference_lookup_failure_keeps_document_pending_for_retry(monkeypatch):
    _, manager, machine, _ = make_machine_setup("maintenance-reference-unavailable")
    log = MaintenanceLog.objects.create(machine=machine, performed_by=manager, summary="Ready")
    document = MaintenanceLogDocument.objects.create(log=log, object_key="machines/lookup.pdf", size_bytes=100)
    delete_object = Mock()
    monkeypatch.setattr(storage, "delete_object", delete_object)
    monkeypatch.setattr(
        "apps.maintenance.document_references.has_key_reference",
        Mock(side_effect=DatabaseError("Reference table unavailable")),
    )

    url = reverse("admin-maintenance-log-document-detail", kwargs={"pk": document.pk})
    assert authenticated_client(manager).delete(url).status_code == 503
    document.refresh_from_db()
    assert document.delete_requested is True
    delete_object.assert_not_called()
    assert not AuditLog.objects.filter(action="maintenance.document_deleted").exists()

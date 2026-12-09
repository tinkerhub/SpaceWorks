from hashlib import sha256

from django.db import transaction
from apps.object_storage_lifecycle import storage_lifecycle
from apps.object_storage_references import private_key_in_use
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.document_storage_charge import current_context
from apps.evidence.storage import StorageUnavailable
from apps.makerspaces import limits
from apps.makerspaces.recompute_imported_objects import maintenance_retained_import_targets
from apps.maintenance import storage
from apps.maintenance.document_references import other_private_reference_exists
from apps.maintenance.models import MaintenanceLog, MaintenanceLogDocument
from apps.maintenance.services_shared import lock_machine, prepare_machine


def finalize_log_document(log, *, actor, object_key):
    with storage_lifecycle(log.machine.makerspace_id) as guard:
        prepare_machine(log.machine, actor, manage=False)
        existing = MaintenanceLogDocument.objects.filter(log=log, object_key=object_key).first()
        if existing is not None:
            if existing.delete_requested:
                raise ValidationError({"object_key": "This document is pending deletion."})
            return existing
        storage.assert_log_document_object_key(object_key, log.machine.makerspace_id, log.machine_id)
        _assert_unused(object_key)
        result = storage.prepare_upload(object_key)
        guard.verify()
        with transaction.atomic():
            machine = lock_machine(log.machine)
            prepare_machine(machine, actor, manage=False)
            locked = MaintenanceLog.objects.select_for_update().get(pk=log.pk, machine=machine)
            _assert_unused(object_key)
            guard.verify()
            charged = limits.add_storage(machine.makerspace, result.size, no_key=True) is True
            document = MaintenanceLogDocument.objects.create(
                log=locked, object_key=object_key, size_bytes=result.size, uploaded_by=actor,
            )
            charge = _charge_metadata(document) if charged else {}
            record(
                actor, "maintenance.document_added", makerspace=machine.makerspace, target=document,
                meta={
                    "log_id": locked.pk, "machine_id": machine.pk,
                    "size_bytes": result.size, "quota_charged": charged, **charge,
                },
            )
            return document


def _assert_unused(object_key):
    if private_key_in_use(object_key):
        raise ValidationError({"object_key": "This document is already attached."})


def delete_log_document(document, *, actor):
    with storage_lifecycle(document.log.machine.makerspace_id) as guard:
        with transaction.atomic():
            machine, pending = _lock_document(actor, document)
            guard.verify(machine.makerspace_id)
            if not pending.delete_requested:
                pending.delete_requested = True
                pending.save(update_fields=["delete_requested"])
                record(
                    actor, "maintenance.document_delete_requested",
                    makerspace=machine.makerspace, target=pending,
                    meta={"before": {"delete_requested": False}, "after": {"delete_requested": True}},
                )

        guard.verify(machine.makerspace_id)
        # A surviving owner keeps the bytes and their storage quota charge.
        object_retained = other_private_reference_exists(pending)
        if not object_retained:
            guard.verify(machine.makerspace_id)
            if not storage.delete_object(pending.object_key):
                raise StorageUnavailable

        with transaction.atomic():
            machine, pending = _lock_document(actor, document)
            guard.verify(machine.makerspace_id)
            if not object_retained and other_private_reference_exists(pending):
                raise StorageUnavailable
            space = machine.makerspace
            meta = {
                "document_id": pending.pk, "log_id": pending.log_id,
                "machine_id": machine.pk, "size_bytes": pending.size_bytes,
            }
            if object_retained:
                targets = maintenance_retained_import_targets(space, pending.object_key)
                if targets:
                    meta["retained_import_targets"] = targets
            elif not limits.is_self_host() and _has_local_document_charge(space, pending):
                before = space.storage_bytes_used
                if before < pending.size_bytes:
                    raise StorageUnavailable
                limits.free_storage(space, pending.size_bytes)
                record(
                    actor, "maintenance.document_quota_released", makerspace=space, target=pending,
                    meta={
                        **meta, "before": {"storage_bytes_used": before},
                        "after": {"storage_bytes_used": before - pending.size_bytes},
                    },
                )
            record(
                actor, "maintenance.document_deleted", makerspace=space, target=pending,
                meta={**meta, "object_retained": object_retained},
            )
            pending.delete()


def _lock_document(actor, document):
    machine = lock_machine(document.log.machine)
    prepare_machine(machine, actor, manage=True)
    locked = MaintenanceLogDocument.objects.select_for_update().get(
        pk=document.pk, log_id=document.log_id, log__machine=machine,
    )
    return machine, locked


def _charge_metadata(document):
    context = current_context()
    if context is None:
        raise StorageUnavailable
    database_id, storage_origin = context
    return {
        "accounting_database_id": database_id,
        "storage_origin": storage_origin,
        "object_key_sha256": sha256(document.object_key.encode()).hexdigest(),
        "row_created_at": document.created_at.isoformat(),
    }


def _has_local_document_charge(space, document):
    markers = AuditLog.objects.filter(
        makerspace=space, target_type=document._meta.label_lower, target_id=str(document.pk),
        action="maintenance.document_added", meta__quota_charged=True,
    )
    if not markers.exists():
        return False
    return markers.filter(meta__contains={
        **_charge_metadata(document), "size_bytes": document.size_bytes,
    }).count() == 1

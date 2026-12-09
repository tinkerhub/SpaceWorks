import json

import pytest

from apps.audit.services import record
from apps.data_export.reference_provenance import ReferenceProvenanceWriter
from apps.integrations.models_destinations import NotificationDestination
from tests.return_helpers import make_space


@pytest.mark.django_db
def test_deleted_destination_audit_is_preserved_as_source_provenance(tmp_path):
    space = make_space("export-audit-destination")
    destination = NotificationDestination.objects.create(
        makerspace=space, channel="telegram", label="Room", telegram_chat_id="-100123",
    )
    created = record(
        None, "notification.destination_created", makerspace=space, target=destination,
    )
    writer = ReferenceProvenanceWriter(tmp_path, space.pk)
    try:
        writer.prepare_rows("audit.AuditLog", [created])
        assert writer.project(created, "target_id", created.target_id) == created.target_id

        original_id = str(destination.pk)
        destination.delete()
        writer.prepare_rows("audit.AuditLog", [created])
        assert writer.project(created, "target_id", created.target_id) == ""
        assert writer.project(created, "target_type", created.target_type) == ""
    finally:
        writer.close()
    provenance = json.loads(writer.path.read_text())
    assert provenance["detail"]["source_target_id"] == original_id
    assert provenance["detail"]["source_target_type"] == "integrations.notificationdestination"


def test_nested_movement_ids_are_namespaced_without_changing_counts():
    from apps.tenant_migration.audit_references import (
        AUDIT_META_REFERENCES,
        SOURCE_ID_PREFIX,
        AuditReferenceDisposition,
    )

    writer = object.__new__(ReferenceProvenanceWriter)
    writer._audit_meta = AUDIT_META_REFERENCES
    writer._source_id_prefix = SOURCE_ID_PREFIX
    writer._audit_disposition = AuditReferenceDisposition

    metadata = {
        "lines": [{
            "product_id": 14,
            "movements": [{"ledger_entry_id": 72, "delta": 3}],
            "after": {"available_quantity": 8},
        }],
    }
    projected = writer._project_audit_meta("stocktake.adjustments_applied", metadata)
    line = projected["lines"][0]
    assert line["product_id"] == f"{SOURCE_ID_PREFIX}14"
    assert line["movements"] == [{"ledger_entry_id": f"{SOURCE_ID_PREFIX}72", "delta": 3}]
    assert line["after"]["available_quantity"] == 8
    assert metadata["lines"][0]["product_id"] == 14

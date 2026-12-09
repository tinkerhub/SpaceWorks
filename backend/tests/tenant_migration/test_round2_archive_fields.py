import csv
import json

import pytest

from apps.data_export import REGISTRY_VERSION
from apps.data_export.fields import ALWAYS_OMITTED
from apps.tenant_migration.archive_stream import (
    LEGACY_COLUMN_DEFAULTS,
    LEGACY_REGISTRY_VERSION,
    PORTABLE_DATASETS,
    PortableArchive,
)
from apps.tenant_migration.insertion_errors import ArchiveFormatError
from apps.tenant_migration.omitted_fields import OMITTED_FIELD_RECONSTRUCTIONS, EMPTY_STRING, NULL
from apps.tenant_migration.tenant_dump_catalog import FIELD_POLICIES
from apps.tenant_migration.tenant_dump_source_projection import (
    TenantDumpProjectionError,
    _source_row_allowed,
)
from apps.tenant_migration.tenant_dump_types import AuthorityDisposition


@pytest.mark.parametrize(("label", "field", "target_value"), [
    ("boxes.QrScanEvent", "target_type_at_scan", NULL),
    ("boxes.QrScanEvent", "target_id_at_scan", NULL),
    ("checkin.CheckinIdentity", "roster_binding", EMPTY_STRING),
    ("machines.MachineServiceRequest", "idempotency_input_digest", EMPTY_STRING),
    ("machines.MachineServiceRequest", "idempotency_scope_digest", NULL),
])
def test_source_scan_targets_and_retry_state_are_reset(label, field, target_value):
    assert (label, field) in ALWAYS_OMITTED
    assert OMITTED_FIELD_RECONSTRUCTIONS[(label, field)] is target_value
    assert FIELD_POLICIES[(label, field)].dispositions == (AuthorityDisposition.RESET,)


def test_lane_d_refuses_unsettled_late_refund_and_preserves_terminal_metadata():
    payment = {
        "status": "canceled",
        "late_refund_due_at": "2026-11-28T10:00:00Z",
        "late_refunded_at": None,
    }
    label = "payments.Payment"
    with pytest.raises(TenantDumpProjectionError, match="unresolved late payment refund"):
        _source_row_allowed(label, payment, 1, None)
    payment["late_refunded_at"] = "2026-11-28T11:00:00Z"
    assert _source_row_allowed(label, payment, 1, None)
    for name in ("late_capture_fingerprint", "late_refund_due_at", "late_refunded_at"):
        assert FIELD_POLICIES[(label, name)].dispositions == (AuthorityDisposition.PRESERVE,)


def test_lane_d_refuses_pending_document_deletion():
    with pytest.raises(TenantDumpProjectionError, match="pending maintenance document deletions"):
        _source_row_allowed("maintenance.MaintenanceLogDocument", {"delete_requested": True}, 1, None)


@pytest.mark.parametrize(("label", "defaults"), LEGACY_COLUMN_DEFAULTS.items())
def test_previous_portable_registry_fills_only_the_known_added_columns(tmp_path, label, defaults):
    dataset = PORTABLE_DATASETS[label]
    current_columns = {column.name for column in dataset.columns}
    assert defaults.keys() <= current_columns
    previous_columns = sorted(current_columns - defaults.keys())
    path = tmp_path / dataset.path
    path.parent.mkdir(parents=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(previous_columns)
        writer.writerow(["" for _ in previous_columns])
    manifest = tmp_path / "migration-manifest.json"
    archive = PortableArchive(tmp_path)

    manifest.write_text(json.dumps({"registry_version": LEGACY_REGISTRY_VERSION}), encoding="utf-8")
    row, = archive.rows(label)
    assert set(row) == current_columns
    assert {field: row[field] for field in defaults} == defaults

    manifest.write_text(json.dumps({"registry_version": REGISTRY_VERSION}), encoding="utf-8")
    with pytest.raises(ArchiveFormatError, match="columns drifted"):
        list(archive.rows(label))

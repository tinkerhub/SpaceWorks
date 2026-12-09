from io import StringIO

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.encryption.crypto import is_envelope
from tests.encryption.conftest import enabled_encryption
from tests.events.certificate_recovery_helpers import certificate_case


@pytest.mark.django_db(transaction=True)
def test_event_snapshot_migration_changes_only_the_tenants_storage_and_restores_guards():
    case = certificate_case("snapshot-migration")
    other = certificate_case("snapshot-other-tenant")
    root = User.objects.create_superuser(username="snapshot-operator")
    pairs = [
        (case.response, other.response, "answers_snapshot", case.response.answers_snapshot),
        (case.certificate, other.certificate, "recipient_name", case.certificate.recipient_name),
    ]
    with enabled_encryption(dual_read=False):
        for _ in range(2):
            call_command(
                "backfill_event_snapshot_storage", makerspace=case.space.pk, actor_id=root.pk,
                batch_size=1, stdout=StringIO(),
            )

        for row, foreign, field, original in pairs:
            model = type(row)
            stored = model.objects.values_list(field, flat=True)
            assert is_envelope(stored.get(pk=row.pk))
            assert getattr(model.objects.get(pk=row.pk), field) == original
            # Inspect the storage of the untouched tenant without asking a
            # strict-mode model read to decrypt its intentionally legacy value.
            assert stored.get(pk=foreign.pk) == foreign.__dict__[field]
            table = connection.ops.quote_name(row._meta.db_table)
            column = connection.ops.quote_name(field)
            with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(f"UPDATE {table} SET {column} = %s WHERE id = %s", ["rewrite", row.pk])

    audits = AuditLog.objects.filter(action="pii.event_snapshot_storage_migrated", makerspace=case.space)
    assert audits.count() == 2
    assert all(entry.actor_id == root.pk and entry.meta["rows"] == 1 for entry in audits)


@pytest.mark.django_db(transaction=True)
def test_snapshot_audit_failure_rolls_back_ciphertext_and_the_trigger_change(monkeypatch):
    case = certificate_case("snapshot-migration-audit-failure")
    root = User.objects.create_superuser(username="snapshot-failed-operator")
    original = case.response.answers_snapshot

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit refused")

    monkeypatch.setattr("apps.events.management.commands.backfill_event_snapshot_storage.audit.record", fail_audit)
    with enabled_encryption(), pytest.raises(RuntimeError, match="audit refused"):
        call_command(
            "backfill_event_snapshot_storage", makerspace=case.space.pk, actor_id=root.pk,
            stdout=StringIO(),
        )

    case.response.refresh_from_db()
    assert case.response.__dict__["answers_snapshot"] == original
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE events_eventfeedbackresponse SET answers_snapshot = %s WHERE id = %s",
            ["replacement", case.response.pk],
        )

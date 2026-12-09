from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.audit.models import AuditLog
from apps.makerspaces.management.commands import recompute_storage
from apps.makerspaces.models import Makerspace
from tests.makerspaces.storage_recompute_support import counter, storage_case  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


def _recompute(case, username):
    call_command("recompute_storage", case.space.slug, actor=username, stdout=StringIO())


def test_storage_reconciliation_audits_the_balance_and_breakdown_once(storage_case):
    case = storage_case
    Makerspace.objects.filter(pk=case.space.pk).update(storage_bytes_used=321)
    _recompute(case, case.actor.username)
    _recompute(case, case.actor.username)

    assert counter(case.space) == 0
    event = AuditLog.objects.get(action="makerspace.storage_recomputed", makerspace_id=case.space.pk)
    assert event.actor_id == case.actor.pk
    assert event.target_id == str(case.space.pk)
    assert event.meta["before"] == {"storage_bytes_used": 321}
    assert event.meta["after"] == {"storage_bytes_used": 0}
    assert event.meta["initiator"] == "operator"
    assert event.meta["breakdown"]["maintenance_documents"] == 0
    assert sum(event.meta["breakdown"].values()) == 0


def test_legacy_recompute_cli_uses_system_attribution(storage_case):
    case = storage_case
    command = recompute_storage.Command()
    command._called_from_command_line = True
    options = command.create_parser("manage.py", "recompute_storage").parse_args([case.space.slug])
    assert options.actor is None
    Makerspace.objects.filter(pk=case.space.pk).update(storage_bytes_used=321)

    call_command("recompute_storage", case.space.slug, stdout=StringIO())

    assert counter(case.space) == 0
    event = AuditLog.objects.get(action="makerspace.storage_recomputed", makerspace_id=case.space.pk)
    assert event.actor_id is None
    assert event.meta["initiator"] == "system"


def test_storage_reconciliation_rolls_back_the_replacement_when_audit_fails(storage_case, monkeypatch):
    case = storage_case
    Makerspace.objects.filter(pk=case.space.pk).update(storage_bytes_used=321)

    def fail(*args, **kwargs):
        raise RuntimeError("storage audit failed")

    monkeypatch.setattr(recompute_storage.audit, "record", fail)
    with pytest.raises(RuntimeError, match="storage audit failed"):
        _recompute(case, case.actor.username)
    assert counter(case.space) == 321


def test_storage_reconciliation_refuses_an_unknown_operator_before_the_counter_write(storage_case):
    case = storage_case
    Makerspace.objects.filter(pk=case.space.pk).update(storage_bytes_used=321)
    with pytest.raises(CommandError, match="No active superuser"):
        _recompute(case, "unknown-storage-operator")
    assert counter(case.space) == 321
    assert case.store.calls == []

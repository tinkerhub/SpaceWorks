import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from importlib import import_module
from io import StringIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.apps import apps
from django.core.management import CommandError, call_command
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.checkin.identity import resolve_principal
from apps.checkin.settings_service import update_settings
from apps.checkin.verification import latest_roster_change
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.models import Makerspace
from apps.tenant_migration.models import SourceMigrationGate, TenantImportJob
from tests.checkin.test_submit_flow import _entry, _product, _space, _submit

pytestmark = pytest.mark.django_db
ROSTER_URL = "https://verified-roster.example.net/active"
NEW_ROSTER_URL = "https://replacement-roster.example.net/active"


@pytest.fixture
def space(settings):
    settings.CHECKIN_API_URL = "https://deployment-roster.example.net/active"
    settings.CHECKIN_REQUIRED_PURPOSE = "Working on a project"
    settings.API_CLIENT_AUTH_REQUIRED = False
    space = _space("roster-binding")
    space.checkin_api_url = ROSTER_URL
    space.save(update_fields=["checkin_api_url"])
    return space


def _digest():
    return hashlib.sha256(f"checkin-roster:v1:{ROSTER_URL}:1".encode()).hexdigest()


def _legacy_request(space, identity, verified_at, **overrides):
    fields = {
        "checkin_identity": identity,
        "checkin_verified_at": verified_at,
    }
    return HardwareRequest.objects.create(
        makerspace=space, requester=identity.user, requester_username=identity.user.username,
        **(fields | overrides),
    )


def _backfill():
    migration = import_module("apps.hardware_requests.migrations.0027_checkin_roster_binding")
    migration.backfill_roster_bindings(
        apps, SimpleNamespace(connection=SimpleNamespace(alias=connection.alias)),
    )


def _bindings(*requests):
    rows = HardwareRequest.objects.filter(pk__in=[row.pk for row in requests])
    by_id = dict(rows.values_list("pk", "checkin_roster_binding"))
    return [by_id[row.pk] for row in requests]


def test_submit_refuses_when_the_verified_roster_changes(space, monkeypatch):
    def fetch_roster(verified_space, *, cached):
        assert verified_space.pk == space.pk
        assert verified_space.checkin_api_url == ROSTER_URL
        assert verified_space.checkin_space_id == 1
        assert cached is False
        Makerspace.objects.filter(pk=space.pk).update(checkin_api_url=NEW_ROSTER_URL, checkin_space_id=2)
        return [_entry()]

    monkeypatch.setattr("apps.checkin.client.fetch_roster", fetch_roster)
    response = _submit(space, _product(space), mid=443, name="Ada Example")

    assert response.status_code == 409, response.content
    assert response.json()["code"] == "invalid_transition"
    assert not HardwareRequest.objects.filter(makerspace=space).exists()
    space.refresh_from_db()
    assert (space.checkin_api_url, space.checkin_space_id) == (NEW_ROSTER_URL, 2)


def _history(space):
    return APIClient().post(
        reverse("checkin:history", args=[space.slug]),
        {"checkin_mid": 443, "name": "Ada Example"}, format="json",
    )


def test_history_rechecks_binding_after_the_roster_fetch(space, monkeypatch):
    identity = resolve_principal(space, _entry())
    _legacy_request(space, identity, timezone.now(), checkin_roster_binding=_digest())

    def fetch_roster(verified_space, *, cached):
        assert verified_space.checkin_api_url == ROSTER_URL and cached is False
        Makerspace.objects.filter(pk=space.pk).update(checkin_api_url=NEW_ROSTER_URL)
        return [_entry()]

    monkeypatch.setattr("apps.checkin.client.fetch_roster", fetch_roster)
    response = _history(space)
    assert response.status_code == 200, response.content
    assert response.json() == {"groups": []}


def test_frozen_source_refuses_history_before_roster_verification(space, monkeypatch):
    now = timezone.now()
    SourceMigrationGate.objects.create(
        makerspace=space, state=SourceMigrationGate.State.QUIESCED, owner_id=uuid4(),
        fencing_token=1, heartbeat_at=now, lease_expires_at=now + timedelta(hours=1),
        presign_drain_until=now, quiesced_at=now,
    )
    fetch = Mock()
    monkeypatch.setattr("apps.checkin.client.fetch_roster", fetch)
    response = _history(space)
    assert response.status_code == 423, response.content
    assert response.json()["code"] == "tenant_migration_quiesced"
    fetch.assert_not_called()


def test_backfill_stamps_provable_rows_and_preserves_other_bindings(space):
    identity = resolve_principal(space, _entry())
    now = timezone.now()
    proven = _legacy_request(space, identity, now)
    unverified = _legacy_request(space, identity, None)
    account = _legacy_request(space, identity, now, checkin_identity=None)
    previously_bound = _legacy_request(space, identity, now, checkin_roster_binding="a" * 64)
    audit.record(None, "checkin.settings_updated", makerspace=space, meta={
        "fields": ["checkin_provider_name", "checkin_required_purpose"],
    })
    audit.record(None, "checkin.settings_updated", makerspace=_space("other-roster"), meta={
        "fields": ["checkin_space_id"],
    })

    locked = []

    def capture(execute, sql, params, many, context):
        if "FOR NO KEY UPDATE" in sql:
            locked.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture):
        _backfill()

    assert _bindings(proven, unverified, account, previously_bound) == [_digest(), "", "", "a" * 64]
    assert 'FROM "hardware_requests_hardwarerequest"' in locked[0]
    assert 'FROM "makerspaces_makerspace"' in locked[1]


@pytest.mark.parametrize("field", ["checkin_api_url", "checkin_space_id"])
def test_backfill_hides_rows_verified_at_or_before_a_roster_change(space, field):
    identity = resolve_principal(space, _entry())
    change = audit.record(None, "checkin.settings_updated", makerspace=space, meta={"fields": [field]})
    boundary = change.created_at
    before = _legacy_request(space, identity, boundary - timedelta(seconds=1))
    same_time = _legacy_request(space, identity, boundary)
    after = _legacy_request(space, identity, boundary + timedelta(seconds=1))

    _backfill()

    assert _bindings(before, same_time, after) == ["", "", _digest()]


@pytest.mark.parametrize("import_status", [TenantImportJob.Status.COMPLETED, TenantImportJob.Status.FINALIZING])
def test_backfill_hides_rows_verified_at_or_before_an_import(space, import_status):
    identity = resolve_principal(space, _entry())
    now = timezone.now()
    job = TenantImportJob.objects.create(
        target_makerspace=space, source_archive_digest="a" * 64, status=import_status,
        expires_at=now + timedelta(days=1),
        terminal_at=now if import_status == TenantImportJob.Status.COMPLETED else None,
    )
    boundary = job.terminal_at or job.updated_at
    before = _legacy_request(space, identity, boundary - timedelta(seconds=1))
    same_time = _legacy_request(space, identity, boundary)
    after = _legacy_request(space, identity, boundary + timedelta(seconds=1))

    _backfill()

    assert _bindings(before, same_time, after) == ["", "", _digest()]


def test_clear_command_blanks_only_selected_tenant_bindings_and_audits_the_change(space, monkeypatch):
    command = import_module("apps.hardware_requests.management.commands.clear_checkin_roster_binding")
    monkeypatch.setattr(command, "BATCH_SIZE", 1)
    identity = resolve_principal(space, _entry())
    now = timezone.now()
    bound = _legacy_request(space, identity, now, checkin_roster_binding=_digest())
    second_bound = _legacy_request(space, identity, now, checkin_roster_binding=_digest())
    blank = _legacy_request(space, identity, now)
    other_space = _space("untouched-roster")
    other = _legacy_request(
        other_space, resolve_principal(other_space, _entry()), now, checkin_roster_binding=_digest(),
    )
    output = StringIO()

    with CaptureQueriesContext(connection) as queries:
        call_command("clear_checkin_roster_binding", "--makerspace", space.slug, stdout=output)
    call_command("clear_checkin_roster_binding", "--makerspace", space.slug, stdout=output)

    assert _bindings(bound, second_bound, blank, other) == ["", "", "", _digest()]
    locks = [query["sql"] for query in queries.captured_queries if "FOR NO KEY UPDATE" in query["sql"]]
    *request_locks, space_lock = locks
    assert len(request_locks) == 3  # two one-row batches and the exhaustion check
    assert all('FROM "hardware_requests_hardwarerequest"' in sql for sql in request_locks)
    assert all('ORDER BY 1 ASC LIMIT 1 FOR NO KEY UPDATE' in sql for sql in request_locks)
    assert 'FROM "makerspaces_makerspace"' in space_lock and space_lock.endswith("FOR NO KEY UPDATE NOWAIT")
    bound.refresh_from_db()
    assert bound.checkin_identity_id == identity.pk and bound.checkin_verified_at == now
    assert output.getvalue().splitlines() == [
        f"Cleared {count} check-in roster bindings for {space.slug}." for count in (2, 0)
    ]
    event = AuditLog.objects.get(action="checkin.roster_bindings_cleared")
    assert event.makerspace_id == space.pk and event.actor_id is None
    assert event.meta["row_count"] == 2
    assert event.meta["operator"] == "deployment_command"
    assert event.meta["cleared_at"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("scenario", ["space-lock-held", "late-binding-committed", "last-attempt-busy"])
def test_clear_handles_a_concurrent_space_writer(space, scenario, monkeypatch):
    identity = resolve_principal(space, _entry())
    now = timezone.now()
    bound = _legacy_request(space, identity, now, checkin_roster_binding=_digest())
    space_locked, clear_attempted = Event(), Event()
    contention = scenario != "late-binding-committed"
    exhausted = scenario == "last-attempt-busy"
    if exhausted:
        command = import_module("apps.hardware_requests.management.commands.clear_checkin_roster_binding")
        monkeypatch.setattr(command, "MAX_ATTEMPTS", 1)

    def write_behind_the_scan():
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '5s'")
                Makerspace.objects.select_for_update(no_key=True).get(pk=space.pk)
                space_locked.set()
                assert clear_attempted.wait(10)
                if contention:
                    request = HardwareRequest.objects.select_for_update(no_key=True).get(pk=bound.pk)
                    # The clear rolled back its update before waiting on our space lock.
                    assert request.checkin_roster_binding == _digest()
                return _legacy_request(space, identity, now, checkin_roster_binding=_digest())
        finally:
            connection.close()

    def signal_first_space_lock(execute, sql, params, many, context):
        if 'FROM "makerspaces_makerspace"' in sql and "NOWAIT" in sql:
            clear_attempted.set()
            if not contention:
                # Make the new binding visible only after the first scan ended.
                holder.result(timeout=10)
        return execute(sql, params, many, context)

    def clear():
        with connection.execute_wrapper(signal_first_space_lock):
            call_command("clear_checkin_roster_binding", makerspace=space.slug, stdout=StringIO())

    with ThreadPoolExecutor(max_workers=1) as pool:
        holder = pool.submit(write_behind_the_scan)
        assert space_locked.wait(10)
        if exhausted:
            with pytest.raises(CommandError, match="makerspace was busy. Retry the command"):
                clear()
        else:
            clear()
        late = holder.result(timeout=10)

    expected_binding = _digest() if exhausted else ""
    assert _bindings(bound, late) == [expected_binding, expected_binding]
    audits = AuditLog.objects.filter(makerspace=space, action="checkin.roster_bindings_cleared")
    assert [meta["row_count"] for meta in audits.values_list("meta", flat=True)] == ([] if exhausted else [2])


def test_replacement_roster_cannot_reuse_principal_with_other_roster_history(space, monkeypatch):
    identity = resolve_principal(space, _entry())
    _legacy_request(space, identity, timezone.now(), checkin_roster_binding=_digest())
    Makerspace.objects.filter(pk=space.pk).update(checkin_api_url=NEW_ROSTER_URL)
    monkeypatch.setattr("apps.checkin.client.fetch_roster", lambda *args, **kwargs: [_entry(name="Different Person")])

    response = _submit(space, _product(space), mid=443, name="Different Person", key="different-roster")

    assert response.status_code == 403, response.content
    identity.user.refresh_from_db()
    assert identity.user.display_name == "Ada Example"
    assert HardwareRequest.objects.filter(makerspace=space).count() == 1


def test_submit_verified_before_binding_clear_cannot_recreate_the_binding(space, monkeypatch):
    identity = resolve_principal(space, _entry())
    committed = _legacy_request(space, identity, timezone.now(), checkin_roster_binding=_digest())

    def verify_during_clear(*args, **kwargs):
        call_command("clear_checkin_roster_binding", makerspace=space.slug)
        return [_entry()]

    monkeypatch.setattr("apps.checkin.client.fetch_roster", verify_during_clear)
    response = _submit(space, _product(space), mid=443, name="Ada Example", key="raced-clear")

    assert response.status_code == 409, response.content
    committed.refresh_from_db()
    assert not committed.checkin_roster_binding
    assert HardwareRequest.objects.filter(makerspace=space).count() == 1


def test_legacy_deployment_default_without_provenance_is_not_backfilled(space):
    Makerspace.objects.filter(pk=space.pk).update(checkin_api_url="")
    space.refresh_from_db()
    identity = resolve_principal(space, _entry())
    request = _legacy_request(space, identity, timezone.now())

    _backfill()

    request.refresh_from_db()
    assert request.checkin_roster_binding == ""


def test_restoring_an_old_roster_url_does_not_restore_old_history(space, monkeypatch):
    identity = resolve_principal(space, _entry())
    _legacy_request(space, identity, timezone.now(), checkin_roster_binding=_digest())
    audit.record(None, "checkin.settings_updated", makerspace=space, meta={"fields": ["checkin_api_url"]})
    monkeypatch.setattr("apps.checkin.client.fetch_roster", lambda *args, **kwargs: [_entry()])

    history = _history(space)

    assert history.status_code == 200, history.content
    assert history.json()["groups"] == []


def test_copying_deployment_url_to_override_preserves_history_and_submission(space, settings, monkeypatch):
    settings.CHECKIN_API_URL = ROSTER_URL
    space.checkin_api_url = ""
    space.save(update_fields=["checkin_api_url"])
    monkeypatch.setattr("apps.checkin.client.fetch_roster", lambda *args, **kwargs: [_entry()])
    product = _product(space)
    assert _submit(space, product, mid=443, name="Ada Example").status_code == 201
    identity = resolve_principal(space, _entry())
    legacy = _legacy_request(space, identity, timezone.now())

    space = update_settings(space, {"checkin_api_url": ROSTER_URL}, actor=None)

    assert latest_roster_change(space) is None
    _backfill()
    assert _bindings(legacy) == [_digest()]
    history = _history(space)
    assert history.status_code == 200, history.content
    assert any(group["status"] == "pending_approval" for group in history.json()["groups"])
    assert _submit(space, product, mid=443, name="Ada Example", key="same-roster").status_code == 201


def test_noop_audit_does_not_hide_older_cutoff_with_missing_snapshots(space):
    legacy = audit.record(None, "checkin.settings_updated", makerspace=space, meta={
        "fields": ["checkin_api_url"], "before": {"roster_binding": None},
    })
    audit.record(None, "checkin.settings_updated", makerspace=space, meta={
        "fields": ["checkin_api_url"],
        "before": {"roster_binding": _digest()}, "after": {"roster_binding": _digest()},
    })
    assert latest_roster_change(space) == legacy.created_at

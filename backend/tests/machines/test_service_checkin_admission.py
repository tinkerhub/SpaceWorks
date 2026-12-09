"""Check-in machine intake rechecks live policy and safely replays accepted jobs."""

from unittest.mock import Mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.transition_services import transition_walk_in_to_account
from apps.audit.models import AuditLog
from apps.checkin import identity, verification
from apps.checkin.client import CheckinUnavailable
from apps.checkin.models import CheckinIdentity
from apps.checkin.settings_service import update_settings
from apps.machines import (
    public_printer_service,
    public_service_intake,
    public_service_legacy,
)
from apps.machines.models import (
    Machine,
    MachineServiceRequest,
    MachineType,
    ServiceRequestFile,
)
from apps.makerspaces.models import Makerspace
from tests.checkin.test_machine_service_views import _entry, _printer_queue, _space
from tests.return_helpers import make_user

pytestmark = pytest.mark.django_db
REPLACEMENT_ROSTER = "https://other.example.test/checkin"


@pytest.fixture(params=["typed", "legacy", "printer"])
def submit_route(request):
    return request.param


def _surface(space, route):
    if route.startswith("printer"):
        queue = _printer_queue(space)
        if route == "printer-upload":
            return "public-printer-service-upload", {
                "queue_id": queue.pk, "kind": "stl", "filename": "case.stl",
            }, public_printer_service
        return "public-printer-service-request", {"queue_id": queue.pk}, public_printer_service

    machine_type = MachineType.objects.create(makerspace=space, slug="router", name="Router")
    machine = Machine.objects.create(makerspace=space, machine_type=machine_type, name="Router", is_public=True)
    if route == "typed-upload":
        return "public-machine-service-upload", {
            "machine_type_id": machine.machine_type_id, "kind": "attachment",
            "filename": "case.pdf", "content_type": "application/pdf",
        }, public_service_intake
    if route == "typed":
        return "public-machine-service-request-submit", {
            "machine_type_id": machine.machine_type_id,
        }, public_service_intake
    return "public-machine-service-request-submit", {"machine_id": machine.pk}, public_service_legacy


def _submit_payload(space, route):
    name, target, _ = _surface(space, route)
    return reverse(name, args=[space.slug]), {
        "title": "Enclosure", "checkin_mid": 443, "name": "Ada Example",
        "idempotency_key": "request-2f76584b", **target,
    }


def _parent_locks(queries):
    tables = [
        query["sql"].partition(' FROM "')[2].partition('"')[0]
        for query in queries.captured_queries
        if "FOR NO KEY UPDATE" in query["sql"]
    ]
    return [table for table in tables if table in (Makerspace._meta.db_table, User._meta.db_table)]


def test_checked_in_retry_binds_payload_without_calling_the_roster(submit_route, monkeypatch):
    space = _space("machine-checkin-replay")
    url, payload = _submit_payload(space, submit_route)
    roster = Mock(return_value=[_entry(), _entry(mid=444)])
    monkeypatch.setattr("apps.checkin.client.fetch_roster", roster)
    client = APIClient()
    with CaptureQueriesContext(connection) as creation_queries:
        accepted = client.post(url, payload, format="json")
    assert accepted.status_code == 201, accepted.data
    order = [Makerspace._meta.db_table, User._meta.db_table]
    assert _parent_locks(creation_queries)[:3] == [Makerspace._meta.db_table, *order]
    assert CheckinIdentity.objects.get(makerspace=space).roster_binding == verification.roster_binding(space)

    roster.side_effect = CheckinUnavailable
    with CaptureQueriesContext(connection) as replay_queries:
        replay = client.post(url, {**payload, "name": "ada   example"}, format="json")
    assert replay.status_code == 201, replay.data
    assert replay.data == accepted.data
    assert _parent_locks(replay_queries) == order
    conflicts = [{"checkin_mid": 444}, {"name": "Someone else"}, {"title": "Another enclosure"}]
    if submit_route != "legacy":
        conflicts.append({"file_ids": [838]})
    for changed in conflicts:
        refused = client.post(url, {**payload, **changed}, format="json")
        assert (refused.status_code, refused.data["code"]) == (409, "service_invalid_transition")
        assert "public_token" not in refused.data
    Makerspace.objects.filter(pk=space.pk).update(checkin_api_url="https://other.example.test/checkin")
    assert client.post(url, payload, format="json").status_code == 409
    roster.assert_called_once()
    assert MachineServiceRequest.objects.filter(makerspace=space).count() == 1
    assert AuditLog.objects.filter(makerspace=space, action="machine_service.submitted").count() == 1


@pytest.mark.parametrize("route", ["typed-upload", "printer-upload"])
def test_stage_locks_space_before_principal(route, monkeypatch):
    space = _space("machine-checkin-upload-lock-order")
    name, target, _ = _surface(space, route)
    monkeypatch.setattr("apps.checkin.client.fetch_roster", Mock(return_value=[_entry()]))
    monkeypatch.setattr("apps.machines.service_storage.presigned_upload", Mock(return_value={
        "url": "https://objects.example.test/upload", "fields": {},
    }))
    with CaptureQueriesContext(connection) as queries:
        response = APIClient().post(
            reverse(name, args=[space.slug]), {"name": "Ada Example", "checkin_mid": 443, **target},
            format="json",
        )

    assert response.status_code == 201, response.data
    assert _parent_locks(queries)[:3] == [Makerspace._meta.db_table, Makerspace._meta.db_table, User._meta.db_table]


def test_replay_checks_converted_account_and_standing(monkeypatch):
    space = _space("machine-checkin-converted")
    url, payload = _submit_payload(space, "typed")
    roster = Mock(return_value=[_entry()])
    monkeypatch.setattr("apps.checkin.client.fetch_roster", roster)
    client = APIClient()
    accepted = client.post(url, payload, format="json")
    assert accepted.status_code == 201, accepted.data
    actor = CheckinIdentity.objects.get(makerspace=space).user
    actor = transition_walk_in_to_account(actor, actor=actor)

    refused = client.post(url, payload, format="json")
    assert (refused.status_code, refused.data["code"]) == (403, "checkin_account_required")
    assert "public_token" not in refused.data
    client.force_authenticate(user=actor)
    assert client.post(url, payload, format="json").data == accepted.data
    User.objects.filter(pk=actor.pk).update(access_status=User.AccessStatus.RESTRICTED)
    refused = client.post(url, payload, format="json")
    assert (refused.status_code, refused.data["code"]) == (403, "checkin_access_restricted")
    roster.assert_called_once()


def test_roster_replacement_during_fetch_refuses_before_creating_a_principal(monkeypatch):
    space = _space("machine-checkin-roster-replaced")
    url, payload = _submit_payload(space, "typed")

    def roster(_makerspace, *, cached):
        assert not cached
        Makerspace.objects.filter(pk=space.pk).update(checkin_api_url=REPLACEMENT_ROSTER)
        return [_entry()]

    monkeypatch.setattr("apps.checkin.client.fetch_roster", roster)
    response = APIClient().post(url, payload, format="json")
    assert (response.status_code, response.data["code"]) == (403, "not_checked_in")
    assert not CheckinIdentity.objects.filter(makerspace=space).exists()
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()


def test_roster_replacement_after_preflight_refuses_before_creating_a_principal(monkeypatch):
    space = _space("machine-checkin-lock-roster")
    url, payload = _submit_payload(space, "typed")
    monkeypatch.setattr("apps.checkin.client.fetch_roster", Mock(return_value=[_entry()]))
    resolve_principal = identity.resolve_principal

    def replace_before_lock(*args, **kwargs):
        update_settings(space, {"checkin_api_url": REPLACEMENT_ROSTER}, actor=None)
        return resolve_principal(*args, **kwargs)

    monkeypatch.setattr(identity, "resolve_principal", replace_before_lock)
    user_count = User.objects.count()
    response = APIClient().post(url, payload, format="json")

    assert (response.status_code, response.data.get("code")) == (409, "invalid_transition")
    assert User.objects.count() == user_count
    assert not CheckinIdentity.objects.filter(makerspace=space).exists()
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()
    assert not AuditLog.objects.filter(makerspace=space, action="checkin.principal_created").exists()


def test_replacement_roster_cannot_refresh_an_existing_principal_with_the_same_mid(monkeypatch):
    space = _space("machine-checkin-mid-reused")
    url, payload = _submit_payload(space, "typed")
    binding = verification.roster_binding(space)
    principal = identity.resolve_principal(space, _entry(), verified_binding=binding)
    last_seen = principal.last_seen_at
    update_settings(space, {"checkin_api_url": REPLACEMENT_ROSTER}, actor=None)
    monkeypatch.setattr("apps.checkin.client.fetch_roster", Mock(return_value=[_entry(name="Another Person")]))

    response = APIClient().post(url, {**payload, "name": "Another Person"}, format="json")

    assert (response.status_code, response.data.get("code")) == (403, "checkin_access_restricted")
    principal.refresh_from_db()
    assert principal.user.display_name == "Ada Example"
    assert principal.last_seen_at == last_seen
    assert principal.roster_binding == binding
    assert CheckinIdentity.objects.filter(makerspace=space).count() == 1
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()
    assert not AuditLog.objects.filter(makerspace=space, action="checkin.principal_name_updated").exists()


def _restore_roster_after_replacement(space):
    original = space.checkin_api_url
    update_settings(space, {"checkin_api_url": REPLACEMENT_ROSTER}, actor=None)
    update_settings(space, {"checkin_api_url": original}, actor=None)


def test_roster_changed_and_restored_during_fetch_refuses_before_creating_a_principal(monkeypatch):
    space = _space("machine-checkin-roster-revised")
    url, payload = _submit_payload(space, "typed")

    def roster(_makerspace, *, cached):
        assert not cached
        _restore_roster_after_replacement(space)
        return [_entry()]

    monkeypatch.setattr("apps.checkin.client.fetch_roster", roster)
    response = APIClient().post(url, payload, format="json")

    assert (response.status_code, response.data.get("code")) == (409, "invalid_transition")
    assert not CheckinIdentity.objects.filter(makerspace=space).exists()
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()
    assert not AuditLog.objects.filter(makerspace=space, action="checkin.principal_created").exists()


@pytest.mark.parametrize("route", ["legacy", "typed", "printer", "typed-upload", "printer-upload"])
@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ("url", 403, "not_checked_in"), ("purpose", 403, "project_required"),
        ("standing", 403, "checkin_access_restricted"), ("revision", 409, "invalid_transition"),
    ],
)
def test_locked_write_refuses_changes_after_verification(route, change, status, code, monkeypatch):
    space = _space("machine-checkin-stale")
    name, target, service = _surface(space, route)
    upstream = Mock(return_value=[_entry()])
    monkeypatch.setattr("apps.checkin.client.fetch_roster", upstream)
    lock = service.lock_public_service_admission

    def change_before_lock(makerspace, actor, authorize):
        if change == "standing":
            User.objects.filter(pk=actor.pk).update(access_status=User.AccessStatus.RESTRICTED)
        elif change == "purpose":
            Makerspace.objects.filter(pk=space.pk).update(checkin_required_purpose="A different purpose")
        elif change == "revision":
            _restore_roster_after_replacement(space)
        else:
            Makerspace.objects.filter(pk=space.pk).update(checkin_api_url=REPLACEMENT_ROSTER)
        return lock(makerspace, actor, authorize)

    monkeypatch.setattr(service, "lock_public_service_admission", change_before_lock)
    presign = Mock(side_effect=AssertionError("upload must be refused before presigning"))
    monkeypatch.setattr("apps.machines.service_storage.presigned_upload", presign)
    payload = {"name": "Ada Example", "checkin_mid": 443, **target}
    if not route.endswith("upload"):
        payload["title"] = "Enclosure"
    response = APIClient().post(reverse(name, args=[space.slug]), payload, format="json")
    assert (response.status_code, response.data.get("code")) == (status, code)
    upstream.assert_called_once()
    presign.assert_not_called()
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()
    assert not ServiceRequestFile.objects.filter(makerspace=space).exists()
    assert not AuditLog.objects.filter(
        makerspace=space, action__in=["machine_service.submitted", "machine_service.file_staged"],
    ).exists()


def test_account_submit_cannot_bypass_a_concurrent_switch_to_checkin(monkeypatch):
    space = _space("machine-checkin-policy-switch", mode="disabled")
    name, target, service = _surface(space, "typed")
    user = make_user("service-policy-switch", access_status=User.AccessStatus.ACTIVE)
    client = APIClient()
    client.force_authenticate(user=user)
    lock = service.lock_public_service_admission

    def switch_mode(makerspace, actor, authorize):
        Makerspace.objects.filter(pk=space.pk).update(public_request_mode="checked_in", checkin_space_id=1)
        return lock(makerspace, actor, authorize)

    monkeypatch.setattr(service, "lock_public_service_admission", switch_mode)
    response = client.post(reverse(name, args=[space.slug]), {**target, "title": "Enclosure"}, format="json")
    assert (response.status_code, response.data["code"]) == (403, "not_checked_in")
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()

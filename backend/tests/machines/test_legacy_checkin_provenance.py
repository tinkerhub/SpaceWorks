from unittest.mock import Mock

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.transition_services import transition_walk_in_to_account
from apps.audit.models import AuditLog
from apps.checkin import identity, verification
from apps.hardware_requests.models import HardwareRequest
from apps.machines import public_service_intake
from apps.machines.models import MachineServiceRequest, ServiceRequestFile
from tests.checkin.test_submit_flow import _product, _submit
from tests.machines.test_service_checkin_admission import _entry, _space, _submit_payload, _surface


pytestmark = pytest.mark.django_db
REPLACEMENT_ROSTER = "https://replacement-roster.example.test/active"


@pytest.fixture
def space(settings):
    settings.API_CLIENT_AUTH_REQUIRED = False
    settings.CHECKIN_API_URL = "https://original-roster.example.test/active"
    space = _space("legacy-machine-checkin")
    space.checkin_api_url = ""
    space.enabled_modules += ["public_inventory", "request_workflow"]
    space.save(update_fields=["checkin_api_url", "enabled_modules"])
    return space


@pytest.fixture
def legacy_actor(space):
    return identity.resolve_principal(space, _entry())


def _prior_job(space, payload, legacy_actor):
    return public_service_intake.submit_typed_request(
        space, {"machine_type_id": payload["machine_type_id"], "title": "Legacy job"}, legacy_actor.user,
    )


def _replace_default(settings, monkeypatch):
    settings.CHECKIN_API_URL = REPLACEMENT_ROSTER
    monkeypatch.setattr("apps.checkin.client.fetch_roster", Mock(return_value=[_entry(name="Replacement Person")]))


def _hardware_history(space, legacy_actor, binding):
    return HardwareRequest.objects.create(
        makerspace=space, requester=legacy_actor.user, requester_username=legacy_actor.user.username,
        checkin_identity=legacy_actor, checkin_verified_at=timezone.now(), checkin_roster_binding=binding,
    )


@pytest.mark.parametrize("old_job", [True, False], ids=["saved-machine-job", "no-historical-proof"])
def test_replaced_deployment_roster_cannot_reuse_legacy_machine_principal(
    space, legacy_actor, settings, monkeypatch, old_job,
):
    url, payload = _submit_payload(space, "typed")
    if old_job:
        _prior_job(space, payload, legacy_actor)
    last_seen = legacy_actor.last_seen_at
    _replace_default(settings, monkeypatch)

    response = APIClient().post(url, {**payload, "name": "Replacement Person"}, format="json")

    assert (response.status_code, response.data.get("code")) == (403, "checkin_access_restricted")
    legacy_actor.refresh_from_db()
    assert legacy_actor.last_seen_at == last_seen
    assert legacy_actor.roster_binding == ""
    assert legacy_actor.user.display_name == "Ada Example"
    assert MachineServiceRequest.objects.filter(makerspace=space).count() == int(old_job)
    assert not AuditLog.objects.filter(makerspace=space, action="checkin.principal_name_updated").exists()


@pytest.mark.parametrize("route", ["typed-upload", "printer-upload"])
def test_replaced_default_refuses_legacy_principal_before_presigning(space, legacy_actor, settings, monkeypatch, route):
    name, target, _ = _surface(space, route)
    _replace_default(settings, monkeypatch)
    presign = Mock(side_effect=AssertionError("do not presign files for an unproven legacy principal"))
    monkeypatch.setattr("apps.machines.service_storage.presigned_upload", presign)

    response = APIClient().post(reverse(name, args=[space.slug]), {
        "checkin_mid": 443, "name": "Replacement Person", **target,
    }, format="json")

    assert (response.status_code, response.data.get("code")) == (403, "checkin_access_restricted")
    presign.assert_not_called()
    assert not ServiceRequestFile.objects.filter(makerspace=space, owner_user_id=legacy_actor.user_id).exists()


@pytest.mark.parametrize("prior_machine", [None, "job", "upload"], ids=["hardware-only", "job", "upload"])
def test_legacy_hardware_borrow_remains_available_without_establishing_machine_proof(
    space, legacy_actor, settings, monkeypatch, prior_machine,
):
    url, payload = _submit_payload(space, "typed")
    _hardware_history(space, legacy_actor, "")
    if prior_machine == "job":
        _prior_job(space, payload, legacy_actor)
    elif prior_machine == "upload":
        monkeypatch.setattr("apps.machines.service_storage.presigned_upload", Mock(return_value={
            "url": "https://objects.example.test/upload", "fields": {},
        }))
        public_service_intake.stage_typed_upload(
            space, {"machine_type_id": payload["machine_type_id"], "kind": "attachment",
                    "filename": "legacy.pdf", "content_type": "application/pdf"}, legacy_actor.user,
        )
    _replace_default(settings, monkeypatch)
    binding = verification.roster_binding(space)
    product = _product(space)
    for key in ("first-borrow", "second-borrow"):
        response = _submit(space, product, mid=443, name="Replacement Person", key=key)
        assert response.status_code == 201, response.data

    bound = HardwareRequest.objects.filter(makerspace=space, checkin_roster_binding=binding)
    assert list(bound.values_list("checkin_identity_id", "requester_id")) == [
        (legacy_actor.pk, legacy_actor.user_id), (legacy_actor.pk, legacy_actor.user_id),
    ]
    legacy_actor.refresh_from_db()
    assert legacy_actor.roster_binding == ""

    response = APIClient().post(url, {**payload, "name": "Replacement Person"}, format="json")

    assert (response.status_code, response.data.get("code")) == (403, "checkin_access_restricted")
    assert MachineServiceRequest.objects.filter(makerspace=space).count() == int(prior_machine == "job")


def test_converted_legacy_machine_principal_requires_its_account_on_replacement_roster(
    space, legacy_actor, settings, monkeypatch,
):
    url, payload = _submit_payload(space, "typed")
    prior = _prior_job(space, payload, legacy_actor)
    actor = transition_walk_in_to_account(legacy_actor.user, actor=None)
    _replace_default(settings, monkeypatch)
    payload["name"] = "Replacement Person"
    client = APIClient()

    response = client.post(url, payload, format="json")
    assert (response.status_code, response.data.get("code")) == (403, "checkin_account_required")
    client.force_authenticate(user=actor)
    response = client.post(url, payload, format="json")

    assert response.status_code == 201, response.data
    new = MachineServiceRequest.objects.filter(makerspace=space).exclude(pk=prior.pk).get()
    assert new.member_id == actor.pk
    legacy_actor.refresh_from_db()
    assert legacy_actor.roster_binding == ""
    assert legacy_actor.user.display_name == "Ada Example"

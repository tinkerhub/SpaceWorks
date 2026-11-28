"""A public request aimed at ONE machine queues for it while it is busy, instead of a 409.

Pooled (``machine_type_id``) proposals already waited while every machine was busy; the
legacy ``machine_id`` path refused unless its machine was idle. Owner decision: queue it.
Identity, module and tenant rules are unchanged, and a machine that is retired, in
maintenance or offline still refuses new work.
"""
import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.machines.models import Machine, MachineServiceRequest
from tests.machines.public_service_helpers import endpoint, service_lab  # noqa: F401 -- fixture
from tests.machines.test_machine_scope_authorization import _manager
from tests.machines.test_machine_scope_surfaces import client_for
from tests.return_helpers import make_space

pytestmark = pytest.mark.django_db(transaction=True)


def _post(lab, machine, **changes):
    space, _, client, _, _ = lab
    return client.post(
        endpoint(space), {"machine_id": machine.pk, "title": "Cut a panel", **changes}, format="json",
    )


def _router(lab, **changes):
    space, _, _, generic, _ = lab
    machine = Machine.objects.get(makerspace=space, machine_type=generic)
    if changes:
        Machine.objects.filter(pk=machine.pk).update(**changes)
        machine.refresh_from_db()
    return machine


@pytest.mark.parametrize("state", [Machine.Status.RUNNING, Machine.Status.RESERVED])
def test_busy_machine_accepts_and_queues_the_request_for_that_machine(service_lab, state):
    space, actor, _, _, _ = service_lab
    machine = _router(service_lab, status=state)

    response = _post(service_lab, machine)

    assert response.status_code == 201, response.data
    assert set(response.data) == {"public_token", "status"}
    row = MachineServiceRequest.objects.get(public_token=response.data["public_token"])
    assert row.status == response.data["status"] == MachineServiceRequest.Status.PENDING
    assert (row.assigned_machine_id, row.bucket.machine_id, row.queue_id) == (machine.pk, machine.pk, None)
    assert row.requester_id == row.member_id == actor.pk
    machine.refresh_from_db()
    assert machine.status == state  # queueing never touches the machine's own status
    assert AuditLog.objects.filter(
        makerspace=space, action="machine_service.submitted", target_id=str(row.pk),
    ).exists()


def test_idle_machine_submission_is_unchanged(service_lab):
    machine = _router(service_lab)
    response = _post(service_lab, machine)
    assert response.status_code == 201, response.data
    row = MachineServiceRequest.objects.get(public_token=response.data["public_token"])
    assert (row.status, row.assigned_machine_id, row.bucket.machine_id) == ("pending", machine.pk, machine.pk)


@pytest.mark.parametrize("state", [Machine.Status.MAINTENANCE, Machine.Status.OFFLINE])
def test_machine_out_of_service_still_refuses(service_lab, state):
    machine = _router(service_lab, status=state)
    response = _post(service_lab, machine)
    assert response.status_code == 409, response.data
    assert response.data["code"] == "service_machine_unavailable"
    assert not MachineServiceRequest.objects.exists()


def test_retired_machine_and_foreign_machine_still_404(service_lab):
    space, _, client, _, _ = service_lab
    retired = _router(service_lab, is_active=False, status=Machine.Status.RUNNING)
    assert _post(service_lab, retired).status_code == 404
    other = make_space("busy-foreign")
    other.enabled_modules = space.enabled_modules
    other.save(update_fields=["enabled_modules"])
    response = client.post(
        endpoint(other), {"machine_id": _router(service_lab, is_active=True).pk, "title": "Cross"}, format="json",
    )
    assert response.status_code == 404
    assert not MachineServiceRequest.objects.exists()


def test_anonymous_requester_is_still_refused_for_a_busy_machine(service_lab):
    from rest_framework.test import APIClient

    space, _, _, _, _ = service_lab
    machine = _router(service_lab, status=Machine.Status.RUNNING)
    response = APIClient().post(endpoint(space), {"machine_id": machine.pk, "title": "Anon"}, format="json")
    assert response.status_code == 401
    assert not MachineServiceRequest.objects.exists()


def test_staff_see_the_queued_request_in_that_machines_queue(service_lab):
    space, _, _, generic, _ = service_lab
    machine = _router(service_lab, status=Machine.Status.RUNNING)
    other = Machine.objects.create(makerspace=space, machine_type=generic, name="Router 2", is_public=True)
    row = MachineServiceRequest.objects.get(public_token=_post(service_lab, machine).data["public_token"])
    url = reverse("admin-machine-service-request-list-create", args=[space.pk])

    mine = _manager(space, "busy-router-mgr", machine=machine)
    listed = client_for(mine).get(url, {"machine": machine.pk})
    assert listed.status_code == 200, listed.data
    assert [item["id"] for item in listed.data] == [row.pk]

    elsewhere = _manager(space, "other-router-mgr", machine=other)
    assert client_for(elsewhere).get(url).data == []

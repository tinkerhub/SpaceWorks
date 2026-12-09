"""Retry keys survive commits, isolate callers and serialize competing creates."""

from threading import Event

import pytest
from django.db import connection
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.machines import role_scope, service_workflow, service_workflow_actions
from apps.machines.models import Machine, MachineServiceRequest, ServiceQueue, ServiceRequestFile
from apps.machines.public_service_intake import submit_typed_request
from apps.machines.service_idempotency import ServiceRetry
from tests.machines.public_service_helpers import endpoint, object_io, post_request, service_lab
from tests.machines.test_public_queue_submission_concurrency import _race
from tests.return_helpers import authenticated_client, make_member, make_user

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("kind", ["typed", "legacy", "printer", "staff"])
def test_same_key_replays_only_matching_submissions(service_lab, kind):
    space, actor, client, generic, printer = service_lab
    machine = Machine.objects.get(makerspace=space, machine_type=generic)
    url = endpoint(space)
    body = {"title": "Bracket", "idempotency_key": "job-1"}
    if kind == "typed":
        body["machine_type_id"] = generic.pk
    elif kind == "legacy":
        body["machine_id"] = machine.pk
    elif kind == "printer":
        queue = ServiceQueue.objects.create(makerspace=space, machine_type=printer, name="Print jobs")
        url = reverse("public-printer-service-request", args=[space.slug])
        body["queue_id"] = queue.pk
    else:
        member = make_member("retry-member", space)
        client = authenticated_client(make_member("retry-manager", space))
        url = reverse("admin-machine-service-request-list-create", args=[space.pk])
        body.update(machine_id=machine.pk, requester_id=member.pk)

    first = client.post(url, body, format="json")
    again = client.post(url, body, format="json")
    conflicting = client.post(url, {**body, "title": "Different"}, format="json")
    assert first.status_code == again.status_code == 201
    assert first.data == again.data
    assert conflicting.status_code == 409
    assert MachineServiceRequest.objects.filter(makerspace=space).count() == 1
    assert AuditLog.objects.filter(action="machine_service.submitted", makerspace=space).count() == 1

    if kind != "staff":
        other = make_user("retry-other", access_status=actor.AccessStatus.ACTIVE)
        other_response = authenticated_client(other).post(url, body, format="json")
        assert other_response.status_code == 201, other_response.data
        assert other_response.data["public_token"] != first.data["public_token"]


def test_reprint_keeps_one_child_per_key_and_accepts_an_intentional_repeat(service_lab):
    space, _, _, generic, _ = service_lab
    job = MachineServiceRequest.objects.get(public_token=post_request(service_lab).data["public_token"])
    actor = make_member("reprint-retry-manager", space)
    machine = Machine.objects.get(makerspace=space, machine_type=generic)
    service_workflow.accept(job, actor)
    service_workflow.start(job, actor, role_scope.EXEMPT, machine_id=machine.pk)
    service_workflow.complete(job, actor, actual_minutes=2, consumptions=[])
    client = authenticated_client(actor)
    url = reverse("admin-machine-service-request-reprint", args=[job.pk])

    first = client.post(url, {"idempotency_key": "first"}, format="json")
    again = client.post(url, {"idempotency_key": "first"}, format="json")
    another = client.post(url, {"idempotency_key": "another"}, format="json")

    assert first.status_code == again.status_code == another.status_code == 200
    assert first.data["id"] == again.data["id"] != another.data["id"]
    assert job.reprints.count() == 2
    assert AuditLog.objects.filter(action="machine_service.reprint_created", makerspace=space).count() == 2


@pytest.mark.django_db(transaction=True)
def test_file_submit_replay_does_not_reopen_the_already_attached_upload(service_lab, object_io):
    space, _, client, _, printer = service_lab
    upload = client.post(endpoint(space, "upload"), {
        "machine_type_id": printer.pk, "kind": "stl", "filename": "part.stl", "content_type": "model/stl",
    }, format="json")
    assert upload.status_code == 201, upload.data
    file = ServiceRequestFile.objects.get(pk=upload.data["file_id"])
    object_io[0][file.object_key] = (b"solid part\nendsolid part", "model/stl")
    payload = {"idempotency_key": "with-upload", "file_ids": [file.pk], "queue_id": upload.data["queue_id"]}

    first = post_request(service_lab, printer, **payload)
    replay = post_request(service_lab, printer, **payload)

    assert first.status_code == replay.status_code == 201
    assert first.data == replay.data
    assert AuditLog.objects.filter(action="machine_service.file_attached", makerspace=space).count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("surface", ["typed", "printer"])
def test_retry_recovers_if_attachment_was_committed_after_initial_lookup(service_lab, object_io, monkeypatch, surface):
    space, _, client, _, printer = service_lab
    upload = client.post(endpoint(space, "upload"), {
        "machine_type_id": printer.pk, "kind": "stl", "filename": "part.stl", "content_type": "model/stl",
    }, format="json")
    assert upload.status_code == 201, upload.data
    staged = ServiceRequestFile.objects.get(pk=upload.data["file_id"])
    object_io[0][staged.object_key] = (b"solid part\nendsolid part", "model/stl")
    url, selector = endpoint(space), {"machine_type_id": printer.pk}
    if surface == "printer":
        url, selector = reverse("public-printer-service-request", args=[space.slug]), {}
    payload = {
        **selector, "title": "Enclosure", "idempotency_key": "racing-attachment",
        "file_ids": [staged.pk], "queue_id": staged.queue_id,
    }
    accepted = client.post(url, payload, format="json")
    assert accepted.status_code == 201, accepted.data

    lookup = ServiceRetry.find
    calls = []

    def miss_until_attachment_check(retry, **kw):
        calls.append(retry)
        return lookup(retry, **kw) if len(calls) > 1 else None

    monkeypatch.setattr(ServiceRetry, "find", miss_until_attachment_check)
    replay = client.post(url, payload, format="json")
    assert replay.status_code == 201, replay.data
    assert replay.data == accepted.data
    assert len(calls) == 2
    assert AuditLog.objects.filter(action="machine_service.file_attached", makerspace=space).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_public_retries_wait_for_one_committed_job(service_lab, monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks")
    space, actor, _, generic, _ = service_lab
    payload = {"machine_type_id": generic.pk, "title": "Cut", "idempotency_key": "same"}
    reached, release = Event(), Event()
    audit = service_workflow_actions._audit_transition

    def pause(*args, **kwargs):
        reached.set()
        assert release.wait(15)
        return audit(*args, **kwargs)

    monkeypatch.setattr(service_workflow_actions, "_audit_transition", pause)

    def send():
        return submit_typed_request(space, payload, actor)

    first, second = _race(send, send, reached, release)
    assert first.pk == second.pk
    assert MachineServiceRequest.objects.filter(makerspace=space).count() == 1
    assert AuditLog.objects.filter(action="machine_service.submitted", makerspace=space).count() == 1

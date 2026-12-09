"""Public eligibility, authoritative assignment and staff printer module gates."""

from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.machines import role_scope, service_workflow
from apps.machines.models import Machine, MachineServiceRequest, MachineType, ServiceQueue, ServiceRequestFile
from apps.payments.models import Payment
from apps.payments.reconciliation import mark_offline
from tests.machines.public_service_helpers import endpoint, object_io, post_request, service_lab
from tests.machines.test_machine_scope_authorization import _manager
from tests.return_helpers import authenticated_client, make_member

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("route", ["legacy", "printer"])
@pytest.mark.parametrize("disable_inventory", [False, True])
def test_compatibility_submit_requires_public_inventory_and_machine(service_lab, route, disable_inventory):
    space, _, client, generic, printer = service_lab
    kind = generic if route == "legacy" else printer
    machine = Machine.objects.get(makerspace=space, machine_type=kind)
    if route == "legacy":
        url, body = endpoint(space), {"machine_id": machine.pk}
    else:
        queue = ServiceQueue.objects.create(makerspace=space, machine_type=kind, name="Printer jobs")
        url = reverse("public-printer-service-request", args=[space.slug])
        body = {"queue_id": queue.pk}
    if disable_inventory:
        space.public_inventory_enabled = False
        space.save(update_fields=["public_inventory_enabled"])
    else:
        machine.is_public = False
        machine.save(update_fields=["is_public"])

    assert client.post(url, {"title": "Bracket", **body}, format="json").status_code == 404
    assert not MachineServiceRequest.objects.filter(makerspace=space).exists()

    space.public_inventory_enabled = True
    space.save(update_fields=["public_inventory_enabled"])
    machine.is_public = True
    machine.save(update_fields=["is_public"])
    response = client.post(url, {"title": "Bracket", **body}, format="json")
    assert response.status_code == 201, response.data


def test_reassignment_revokes_original_teams_access_to_job_file_and_payment(service_lab, object_io, monkeypatch):
    space, requester, client, generic, _ = service_lab
    original = Machine.objects.get(makerspace=space, machine_type=generic)
    assigned = Machine.objects.create(makerspace=space, machine_type=generic, name="Second router")
    old_team = _manager(space, "intake-router-team", machine=original)
    new_team = _manager(space, "running-router-team", machine=assigned)
    dispatcher = make_member("router-dispatcher", space)
    response = client.post(endpoint(space), {"machine_id": original.pk, "title": "Cut"}, format="json")
    assert response.status_code == 201, response.data
    assert response.data["status"] == "pending"
    job = MachineServiceRequest.objects.get(public_token=response.data["public_token"])
    file = ServiceRequestFile.objects.create(
        makerspace=space, service_request=job, machine=original, kind="attachment",
        object_key="service/router/example.pdf", owner_user_id=requester.pk, attached_at=timezone.now(),
    )
    old_client, new_client = authenticated_client(old_team), authenticated_client(new_team)
    detail = reverse("admin-machine-service-request-detail", args=[job.pk])
    finish = reverse("admin-machine-service-request-complete", args=[job.pk])
    file_url = reverse("admin-machine-service-file-url", args=[file.pk])
    accept = reverse("admin-machine-service-request-accept", args=[job.pk])

    assert old_client.get(detail).data["assigned_machine"]["id"] == original.pk
    accepted = old_client.post(accept, {"estimated_minutes": 2}, format="json")
    assert accepted.status_code == 200, accepted.data
    assert accepted.data["status"] == "accepted"
    assert accepted.data["estimated_minutes"] == 2
    service_workflow.start(job, dispatcher, role_scope.EXEMPT, machine_id=assigned.pk)

    assert old_client.get(detail).status_code == 404
    assert old_client.get(file_url).status_code == 404
    assert old_client.post(finish, {"actual_minutes": 2}, format="json").status_code == 404
    presign = reverse("admin-machine-service-file-presign", args=[job.pk])
    upload = new_client.post(presign, {"filename": "plan.pdf", "content_type": "application/pdf"}, format="json")
    assert upload.status_code == 201, upload.data
    assert ServiceRequestFile.objects.get(pk=upload.data["file_id"]).machine_id == assigned.pk
    from apps.admin_api import views_machine_service_actions

    resolve = views_machine_service_actions._manageable_request
    with monkeypatch.context() as stale_preflight:
        results = iter([job, None])

        def resolve_after_race(actor, pk):
            return next(results) or resolve(actor, pk)

        stale_preflight.setattr(views_machine_service_actions, "_manageable_request", resolve_after_race)
        assert old_client.post(finish, {"actual_minutes": 2}, format="json").status_code == 404
    assigned.refresh_from_db()
    assert assigned.status == Machine.Status.RUNNING
    current = new_client.get(detail)
    assert current.status_code == 200, current.data
    assert current.data["assigned_machine"]["id"] == assigned.pk
    completed = new_client.post(finish, {"actual_minutes": 2}, format="json")
    assert completed.status_code == 200, completed.data
    assert completed.data["status"] == "completed"
    assert completed.data["actual_minutes"] == 2

    payment = Payment.objects.create(
        makerspace=space, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST, subject_id=job.pk,
        member=requester, amount=Decimal("12.00"), currency="usd", created_by=dispatcher,
    )
    with pytest.raises(PermissionDenied):
        mark_offline(payment, old_team)
    assert mark_offline(payment, new_team).status == Payment.Status.PAID_OFFLINE


def test_printer_off_preserves_existing_jobs_and_disables_new_intake(service_lab):
    space, _, _, _, printer = service_lab
    printer_job = MachineServiceRequest.objects.get(
        public_token=post_request(service_lab, printer).data["public_token"],
    )
    local = MachineType.objects.create(makerspace=space, slug=printer.slug, name="Local service")
    Machine.objects.create(makerspace=space, machine_type=local, name="Local tool", is_public=True)
    local_job = MachineServiceRequest.objects.get(public_token=post_request(service_lab, local).data["public_token"])
    member = make_member("printer-off-member", space)
    client = authenticated_client(make_member("printer-off-manager", space))
    printer_machine = Machine.objects.get(makerspace=space, machine_type=printer)
    space.enabled_modules.remove("printing")
    space.save(update_fields=["enabled_modules"])
    url = reverse("admin-machine-service-request-list-create", args=[space.pk])

    assert {row["id"] for row in client.get(url).data} == {local_job.pk, printer_job.pk}
    assert client.get(reverse("admin-machine-service-request-detail", args=[printer_job.pk])).status_code == 200
    assert client.post(reverse("admin-machine-service-request-accept", args=[printer_job.pk]), {}, format="json").status_code == 400
    reject = reverse("admin-machine-service-request-reject", args=[printer_job.pk])
    assert client.post(reject, {"reason": "Print intake disabled"}, format="json").data["status"] == "rejected"
    assert client.post(url, {
        "machine_id": printer_machine.pk, "requester_id": member.pk, "title": "Off",
    }, format="json").status_code == 400
    manual = reverse("admin-machine-service-printer-typed-manual-usage", args=[space.pk])
    response = client.post(manual, {
        "machine_id": printer_machine.pk, "duration_minutes": 30, "outcome": "success", "percent_complete": 100,
    }, format="json")
    assert response.status_code == 201, response.data

"""The staff service responses mirror the scope of cash and reprint actions."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.accounts.rbac import Action
from apps.machines.models import MachineServiceRequest
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole
from apps.payments.models import Payment
from tests.machines.test_machine_scope_authorization import (
    _client,
    _service_request,
    _user,
)
from tests.machines.test_machine_scope_authorization import (
    scoped_lab as shared_scoped_lab,
)

pytestmark = pytest.mark.django_db
scoped_lab = shared_scoped_lab


def _action(row, action):
    return reverse(f"admin-machine-service-request-{action}", args=[row.pk])


def _charge(row, staff):
    return Payment.objects.create(
        makerspace=row.makerspace, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST,
        subject_id=row.pk, member=row.requester, amount=Decimal("5.00"), currency="usd", created_by=staff,
    )


def _flags(row_data):
    return row_data["can_record_payment"], row_data["can_reprint"]


def test_direct_collect_broadens_visibility_without_broadening_actions(scoped_lab):
    space, manager = scoped_lab["space"], scoped_lab["laser_manager"]
    role = MakerspaceMembership.objects.get(makerspace=space, user=manager).assigned_role
    role.granted_actions = [Action.MANAGE_MACHINES, Action.COLLECT_SERVICE_REQUEST]
    role.save(update_fields=["granted_actions"])
    managed = _service_request(space, scoped_lab["laser"])
    reassigned = _service_request(space, scoped_lab["laser"])
    reassigned.assigned_machine = scoped_lab["printer"]
    reassigned.save(update_fields=["assigned_machine"])
    for row in (managed, reassigned):
        _charge(row, manager)
    client = _client(manager)

    response = client.get(reverse("admin-machine-service-request-list-create", args=[space.pk]))
    assert response.status_code == 200, response.data
    assert {row["id"]: _flags(row) for row in response.data} == {
        managed.pk: (True, True), reassigned.pk: (False, False),
    }
    assert _flags(client.get(_action(reassigned, "detail")).data) == (False, False)
    assert client.post(_action(reassigned, "record-manual-payment"), {}, format="json").status_code == 403
    assert client.post(_action(reassigned, "reprint"), {}, format="json").status_code == 404

    settled = client.post(_action(managed, "record-manual-payment"), {}, format="json")
    assert settled.status_code == 200, settled.data
    assert _flags(settled.data) == (False, True)
    assert settled.data["payment"]["status"] == Payment.Status.PAID_OFFLINE
    reprint = client.post(_action(managed, "reprint"), {}, format="json")
    assert reprint.status_code == 200, reprint.data
    assert _flags(reprint.data) == (False, False)


def test_collect_only_job_flags_are_both_false(scoped_lab):
    space = scoped_lab["space"]
    desk = _user("service-capability-desk")
    role = MakerspaceRole.objects.create(
        makerspace=space, name="Service desk", slug="service-capability-desk",
        granted_actions=[Action.COLLECT_SERVICE_REQUEST],
    )
    MakerspaceMembership.objects.create(user=desk, makerspace=space, role="custom", assigned_role=role)
    job = _service_request(space, scoped_lab["laser"])
    _charge(job, desk)

    client = _client(desk)
    response = client.get(_action(job, "detail"))
    assert response.status_code == 200, response.data
    assert _flags(response.data) == (False, False)
    for action in ["record-manual-payment", "reprint"]:
        assert client.post(_action(job, action), {}, format="json").status_code == 403


@pytest.mark.parametrize(
    ("job_status", "allowed"),
    [
        (MachineServiceRequest.Status.PENDING, False),
        (MachineServiceRequest.Status.ACCEPTED, False),
        (MachineServiceRequest.Status.FAILED, True),
        (MachineServiceRequest.Status.COMPLETED, True),
        (MachineServiceRequest.Status.COLLECTED, True),
        (MachineServiceRequest.Status.CANCELLED, False),
    ],
)
def test_reprint_flag_tracks_workflow_eligibility(scoped_lab, job_status, allowed):
    job = _service_request(scoped_lab["space"], scoped_lab["laser"], status=job_status)
    client = _client(scoped_lab["laser_manager"])
    detail = client.get(_action(job, "detail"))
    assert detail.status_code == 200, detail.data
    assert _flags(detail.data) == (False, allowed)
    response = client.post(_action(job, "reprint"), {}, format="json")
    assert response.status_code == (200 if allowed else 409), response.data


def test_pending_payment_and_file_authority_are_independent_of_collection(scoped_lab):
    space, manager = scoped_lab["space"], scoped_lab["laser_manager"]
    role = MakerspaceMembership.objects.get(makerspace=space, user=manager).assigned_role
    role.granted_actions = [Action.MANAGE_MACHINES, Action.COLLECT_SERVICE_REQUEST]
    role.save(update_fields=["granted_actions"])
    job = _service_request(space, scoped_lab["printer"])
    _charge(job, manager)
    client = _client(manager)

    result = client.get(_action(job, "detail"))
    assert result.status_code == 200, result.data
    assert result.data["can_collect"] is True
    assert result.data["can_record_payment"] is False
    assert result.data["can_access_files"] is False
    assert client.post(_action(job, "collect"), {}, format="json").status_code == 200


def test_reprint_projects_original_attachment_under_original_scope(scoped_lab):
    from django.utils import timezone
    from apps.machines.models import ServiceRequestFile

    space, manager = scoped_lab["space"], scoped_lab["laser_manager"]
    root = _service_request(space, scoped_lab["laser"], status=MachineServiceRequest.Status.FAILED)
    attachment = ServiceRequestFile.objects.create(
        makerspace=space, machine=scoped_lab["laser"], service_request=root,
        owner_user_id=root.requester_id, object_key="private/original.pdf", kind="attachment", attached_at=timezone.now(),
        original_filename="original.pdf", size_bytes=42, content_type="application/pdf",
    )
    client = _client(manager)
    reprint = client.post(_action(root, "reprint"), {}, format="json")
    assert reprint.status_code == 200, reprint.data
    assert reprint.data["can_access_files"] is True
    assert [file["id"] for file in reprint.data["files"]] == [attachment.pk]

    root.assigned_machine = scoped_lab["printer"]
    root.save(update_fields=["assigned_machine"])
    child = MachineServiceRequest.objects.get(pk=reprint.data["id"])
    detail = client.get(_action(child, "detail"))
    assert detail.status_code == 200, detail.data
    assert detail.data["files"] == []

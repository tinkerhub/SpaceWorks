"""A machine running a service job is freed only by finishing that job."""

import pytest
from rest_framework.exceptions import ValidationError

from apps.machines import role_scope, services
from apps.machines.models import Machine, MachineType
from apps.machines.service_workflow import accept, complete, start, submit
from tests.return_helpers import make_member, make_space

pytestmark = pytest.mark.django_db


def _running(slug):
    space = make_space(slug)
    manager = make_member(f"{slug}-manager", space)
    kind = MachineType.objects.create(
        makerspace=space, slug=slug, name=slug.title(),
        capability_config={"metering_unit": "minutes", "requires_booking": False},
    )
    machine = Machine.objects.create(makerspace=space, machine_type=kind, name="Laser")
    job = submit(machine, manager, actor=manager, requester_name="R", contact_email="r@test", contact_phone="1", title="Sign")
    accept(job, manager)
    start(job, manager, role_scope.EXEMPT, machine_id=machine.pk)
    machine.refresh_from_db()
    assert machine.status == Machine.Status.RUNNING
    return manager, machine, job


@pytest.mark.parametrize("status", [Machine.Status.IDLE, Machine.Status.MAINTENANCE, Machine.Status.OFFLINE])
def test_a_manual_status_change_cannot_free_a_machine_with_a_job_in_progress(status):
    manager, machine, job = _running(f"guard-status-{status}")

    with pytest.raises(ValidationError, match=f"#{job.pk}"):
        services.set_status(machine, manager, status)

    machine.refresh_from_db()
    assert machine.status == Machine.Status.RUNNING


def test_retiring_a_machine_with_a_job_in_progress_is_refused():
    manager, machine, job = _running("guard-retire")

    with pytest.raises(ValidationError, match="Complete or fail that job"):
        services.retire_machine(machine, manager)

    machine.refresh_from_db()
    assert (machine.is_active, machine.status) == (True, Machine.Status.RUNNING)


def test_once_the_job_finishes_status_and_retirement_work_again():
    manager, machine, job = _running("guard-after")
    complete(job, manager, actual_minutes=4, consumptions=[])

    services.set_status(machine, manager, Machine.Status.MAINTENANCE)
    retired = services.retire_machine(machine, manager)

    assert (retired.is_active, retired.status) == (False, Machine.Status.OFFLINE)

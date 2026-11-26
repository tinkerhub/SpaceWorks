"""A job that used more than its pool holds still completes; the gap is audited, not refused."""

from decimal import Decimal

import pytest

from apps.audit.models import AuditLog
from apps.machines import role_scope
from apps.machines.models import Machine, MachineConsumableAdjustment, MachineServiceRequest, MachineType
from apps.machines.service_consumable_pools import correct_pool, create_pool
from apps.machines.service_workflow import accept, complete, fail, start, submit
from tests.return_helpers import make_space, make_user

pytestmark = pytest.mark.django_db


def _pooled_job(slug, initial="100", planned="40"):
    space, actor = make_space(slug), make_user(f"{slug}-actor")
    kind = MachineType.objects.create(
        makerspace=space, slug=slug, name=slug.title(),
        capability_config={"metering_unit": "weight", "requires_booking": False},
    )
    machine = Machine.objects.create(makerspace=space, machine_type=kind, name="Extruder")
    pool = create_pool(space, actor, material="Pellets", initial_grams=initial, machine=machine)
    job = submit(machine, actor, actor=actor, requester_name="R", contact_email="r@test", contact_phone="1", title="Job")
    accept(job, actor)
    start(job, actor, role_scope.EXEMPT, machine_id=machine.pk, consumable_pool_id=pool.pk, planned_grams=planned)
    return actor, machine, pool, job


def _reconcile_audit(pool):
    return AuditLog.objects.filter(action="machine_consumable_pool.reconcile", meta__pool_id=pool.pk).latest("id")


def test_overrun_completion_empties_the_pool_and_audits_the_shortfall():
    actor, machine, pool, job = _pooled_job("overrun-complete")
    correct_pool(pool, actor, quantity_delta="-50", reason="Drawn elsewhere")  # 10 left beyond the 40 reserved

    complete(job, actor, actual_minutes=5, consumptions=[], actual_quantity="70")

    job.refresh_from_db()
    pool.refresh_from_db()
    machine.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.COMPLETED
    assert machine.status == Machine.Status.IDLE
    assert (job.actual_consumed_grams, pool.remaining_grams) == (Decimal("70.00"), Decimal("0.00"))
    assert _reconcile_audit(pool).meta["shortfall"] == "20.00"


def test_overrun_on_an_already_empty_pool_writes_no_zero_adjustment():
    actor, machine, pool, job = _pooled_job("overrun-empty")
    correct_pool(pool, actor, quantity_delta="-60", reason="Drawn elsewhere")  # pool now 0

    fail(job, actor, reason="Clog", percent_complete=90, actual_minutes=3, consumptions=[], actual_quantity="55")

    job.refresh_from_db()
    pool.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.FAILED
    assert pool.remaining_grams == Decimal("0.00")
    assert not MachineConsumableAdjustment.objects.filter(
        consumable_pool=pool, kind=MachineConsumableAdjustment.Kind.RECONCILE
    ).exists()
    audit = _reconcile_audit(pool)
    assert (audit.meta["shortfall"], audit.meta["adjustment_id"]) == ("15.00", None)


def test_a_refund_the_pool_cannot_hold_is_capped_at_its_initial_quantity():
    actor, machine, pool, job = _pooled_job("refund-capped")
    correct_pool(pool, actor, quantity_delta="30", reason="Restocked")  # 90 of 100

    complete(job, actor, actual_minutes=5, consumptions=[], actual_quantity="0")

    pool.refresh_from_db()
    assert pool.remaining_grams == Decimal("100.00")
    assert _reconcile_audit(pool).meta["uncredited"] == "30.00"

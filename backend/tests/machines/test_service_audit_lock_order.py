"""Competing writes serialize on PostgreSQL without inverting job and machine locks."""

from decimal import Decimal
from threading import Event

import pytest
from django.db import connection

from apps.audit import services as audit
from apps.machines import role_scope, service_consumable_pools, service_workflow
from apps.machines.models import Machine, MachineUsageEntry, MakerspaceMachineTypePricing
from apps.machines.service_consumable_pools import create_pool, log_typed_manual_usage
from apps.payments.models import Payment
from tests.machines.public_service_helpers import service_lab
from tests.machines.test_public_queue_submission_concurrency import _race

pytestmark = pytest.mark.django_db(transaction=True)


def _job(shop):
    space, actor, _, kind, _ = shop
    machine = Machine.objects.get(makerspace=space, machine_type=kind)
    job = service_workflow.submit(machine, actor, requester_name="Maker", contact_email="", contact_phone="", title="Cut")
    service_workflow.accept(job, actor)
    return job, actor, machine


def test_job_completion_waits_behind_linked_manual_usage(service_lab, monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks")
    job, actor, machine = _job(service_lab)
    pool = create_pool(job.makerspace, actor, material="Stock", initial_grams=100, machine=machine)
    service_workflow.start(job, actor, role_scope.EXEMPT, machine_id=machine.pk, consumable_pool_id=pool.pk, planned_grams=20)
    reached, release = Event(), Event()
    lock_pool = service_consumable_pools._locked_pool

    def hold_usage(*args, **kwargs):
        reached.set()
        assert release.wait(15)
        return lock_pool(*args, **kwargs)

    monkeypatch.setattr(service_consumable_pools, "_locked_pool", hold_usage)

    def record_usage():
        return log_typed_manual_usage(
            machine, actor, service_request=job, pool=pool, grams=2,
            duration_minutes=10, outcome="success", percent_complete=100,
        )

    def complete():
        return service_workflow.complete(job, actor, actual_minutes=8, consumptions=[], actual_grams=10)

    entry, completed = _race(record_usage, complete, reached, release)
    pool.refresh_from_db()
    machine.refresh_from_db()
    assert completed.status == "completed"
    assert entry.source == MachineUsageEntry.Source.TYPED_MANUAL and entry.service_request_id == job.pk
    assert pool.remaining_grams == 88 and machine.status == Machine.Status.IDLE


def test_priced_completion_serializes_with_same_machine_submission(service_lab, monkeypatch):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks")
    space, _, _, kind, _ = service_lab
    space.enabled_modules.append("payments")
    space.save(update_fields=["enabled_modules"])
    kind.capability_config = {"metering_unit": "minutes", "requires_booking": False}
    kind.save(update_fields=["capability_config"])
    MakerspaceMachineTypePricing.objects.create(
        makerspace=space, machine_type=kind, payment_enabled=True, flat_fee=Decimal("3.00"),
    )
    job, actor, machine = _job(service_lab)
    service_workflow.start(job, actor, role_scope.EXEMPT, machine_id=machine.pk)
    reached, release = Event(), Event()
    record = audit.record

    def hold_completion(actor, action, **kwargs):
        if action == "machine_service.completed":
            reached.set()
            assert release.wait(15)
        return record(actor, action, **kwargs)

    monkeypatch.setattr(audit, "record", hold_completion)

    def complete():
        return service_workflow.complete(job, actor, actual_minutes=4, consumptions=[])

    def submit():
        return service_workflow.submit(machine, actor, requester_name="Maker", contact_email="", contact_phone="", title="Another")

    completed, submitted = _race(complete, submit, reached, release)
    assert (completed.status, submitted.status) == ("completed", "pending")
    assert Payment.objects.get(
        makerspace=space, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST, subject_id=job.pk,
    ).amount == Decimal("3.00")

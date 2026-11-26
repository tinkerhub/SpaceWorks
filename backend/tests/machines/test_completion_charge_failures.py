"""A charge that fails at completion never blocks the job, and is never silent either."""

import logging
from decimal import Decimal

import pytest

from apps.audit.models import AuditLog
from apps.machines import role_scope
from apps.machines.models import Machine, MachineServiceRequest, MachineType, MakerspaceMachineTypePricing
from apps.machines.service_workflow import accept, complete, start, submit
from tests.return_helpers import make_space, make_user

pytestmark = pytest.mark.django_db


def _boom(*args, **kwargs):
    raise RuntimeError("payment provider down")


def _started_priced_job(slug):
    space, actor = make_space(slug), make_user(f"{slug}-actor")
    kind = MachineType.objects.create(
        makerspace=space, slug=slug, name=slug.title(),
        capability_config={"metering_unit": "count", "requires_booking": False},
    )
    machine = Machine.objects.create(makerspace=space, machine_type=kind, name="Plotter")
    MakerspaceMachineTypePricing.objects.create(
        makerspace=space, machine_type=kind, rate_per_unit=Decimal("1.50"), payment_enabled=True,
    )
    job = submit(machine, actor, actor=actor, requester_name="R", contact_email="r@test", contact_phone="1", title="Job")
    accept(job, actor)
    start(job, actor, role_scope.EXEMPT, machine_id=machine.pk)
    return actor, job


def _assert_completed_and_reported(job, stage, caplog):
    job.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.COMPLETED
    audit = AuditLog.objects.get(action="machine_service_request.charge_failed", target_id=str(job.pk))
    assert audit.meta["stage"] == stage
    assert "machine_service_charge_failed" in caplog.text


def test_a_failed_counter_charge_is_logged_and_audited(monkeypatch, caplog):
    actor, job = _started_priced_job("charge-fail-counter")
    monkeypatch.setattr("apps.machines.service_payments.requires_counter_settlement", lambda request: True)
    monkeypatch.setattr("apps.payments.offline_payments.create_offline_payment", _boom)

    with caplog.at_level(logging.ERROR, logger="apps.machines.service_payments"):
        complete(job, actor, actual_minutes=5, consumptions=[], actual_quantity="4")

    _assert_completed_and_reported(job, "counter", caplog)


def test_a_failed_online_charge_is_logged_and_audited(monkeypatch, caplog):
    actor, job = _started_priced_job("charge-fail-online")
    monkeypatch.setattr("apps.machines.service_payments.requires_counter_settlement", lambda request: False)
    monkeypatch.setattr("apps.machines.service_payments.online_payments_enabled", lambda *args: True)
    monkeypatch.setattr("apps.payments.availability.online_payments_enabled", lambda *args: True)
    monkeypatch.setattr("apps.machines.service_payments.create_payment", _boom)

    with caplog.at_level(logging.ERROR, logger="apps.machines.service_payments"):
        complete(job, actor, actual_minutes=5, consumptions=[], actual_quantity="4")

    _assert_completed_and_reported(job, "online", caplog)

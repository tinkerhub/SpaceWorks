"""Review, start and termination preserve the run, stock and audit history together."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.machines import role_scope, service_workflow, services
from apps.machines.models import Machine, MachineConsumable, MachineServiceRequest, ServiceBucket
from apps.machines.service_consumable_pools import create_pool, retire_pool
from apps.machines.service_reports import build_printer_service_report
from apps.machines.services_consumables import log_consumption
from apps.makerspaces.module_install import ModuleInstallError, uninstall_module
from apps.payments.models import Payment
from tests.machines.public_service_helpers import endpoint, post_request, service_lab
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


def _staff_action(client, job, action, **body):
    return client.post(reverse(f"admin-machine-service-request-{action}", args=[job.pk]), body, format="json")


def _printer_job(lab, **payload):
    space, _, _, _, printer = lab
    response = post_request(lab, printer, **payload)
    assert response.status_code == 201, response.data
    job = MachineServiceRequest.objects.get(public_token=response.data["public_token"])
    manager = make_member("settlement-manager", space)
    machine = Machine.objects.get(makerspace=space, machine_type=printer)
    pool = create_pool(space, manager, material="PLA", color="Black", initial_grams=100, machine=machine)
    return job, manager, machine, pool


def _event(action, row):
    return AuditLog.objects.get(action=action, makerspace_id=row.makerspace_id, target_id=str(row.pk))


def test_review_preserves_proposal_and_start_persists_edited_estimate_with_reservation(service_lab):
    job, manager, machine, pool = _printer_job(service_lab, quantity=4, estimated_filament_grams="35.00")
    client = authenticated_client(manager)
    submitted = _event("machine_service.submitted", job).meta
    assert (submitted["requested_copies"], submitted["requested_grams"], submitted["queue_id"]) == (4, "35.00", job.queue_id)
    assert _staff_action(client, job, "accept", accepted_copies=5).status_code == 400

    response = _staff_action(client, job, "accept", estimated_minutes=30, planned_grams="20", accepted_copies=2)
    assert response.status_code == 200, response.data
    assert response.data["accepted_copies"] == 2
    job.refresh_from_db()
    assert job.capability_payload["estimated_grams"] == "35.00"
    accepted = _event("machine_service.accepted", job).meta
    assert accepted["old_status"] == "pending"
    assert accepted["plan_before"]["planned_grams"] == "0.00"
    assert accepted["plan_after"]["planned_grams"] == "20.00"

    response = _staff_action(client, job, "start", machine_id=machine.pk, estimated_minutes=42,
                             consumable_pool_id=pool.pk, planned_grams="20")
    assert response.status_code == 200, response.data
    job.refresh_from_db()
    assert (job.estimated_minutes, job.run_estimated_minutes, job.reserved_grams) == (42, 42, Decimal("20"))
    started = _event("machine_service.started", job).meta
    assert (started["plan_before"]["estimated_minutes"], started["plan_after"]["estimated_minutes"]) == (30, 42)
    change = _event("machine.status_changed", machine).meta
    assert (change["old"], change["new"], change["request_id"]) == ("idle", "running", job.pk)


def test_print_lifecycle_is_visible_in_the_staff_makerspace_audit_log(service_lab):
    job, manager, machine, pool = _printer_job(service_lab)
    client = authenticated_client(manager)
    for action, body in (
        ("accept", {"estimated_minutes": 20, "planned_grams": "15"}),
        ("start", {"machine_id": machine.pk, "consumable_pool_id": pool.pk, "planned_grams": "15"}),
        ("complete", {"actual_minutes": 18, "actual_grams": "12"}),
        ("collect", {}),
    ):
        response = _staff_action(client, job, action, **body)
        assert response.status_code == 200, response.data

    filters = {"makerspace": job.makerspace_id, "target_type": job._meta.label_lower, "target_id": str(job.pk)}
    audit_url = reverse("admin-audit-logs")
    response = client.get(audit_url, filters)
    assert response.status_code == 200, response.data
    events = {event["action"]: event for event in response.data["results"]}
    assert set(events) == {f"machine_service.{action}" for action in (
        "submitted", "accepted", "assigned", "started", "completed", "collected",
    )}
    assert events["machine_service.completed"]["actor"] == manager.pk
    assert events["machine_service.completed"]["meta"]["actual_grams"] == "12.00"

    other_space = make_space("unrelated-service-audit")
    foreign_auditor = authenticated_client(make_member("unrelated-service-auditor", other_space))
    foreign_response = foreign_auditor.get(audit_url, filters)
    assert foreign_response.status_code == 200, foreign_response.data
    assert foreign_response.data["count"] == 0


def test_legacy_accept_payload_allows_a_historical_copy_count_outside_the_new_column_range(service_lab):
    quantity = 2_147_483_648
    job, manager, _, _ = _printer_job(service_lab, quantity=quantity)
    client = authenticated_client(manager)

    assert _staff_action(client, job, "accept", accepted_copies=quantity).status_code == 400
    response = _staff_action(client, job, "accept", estimated_minutes=30, planned_grams="20")

    assert response.status_code == 200, response.data
    assert response.data["status"] == "accepted"
    assert response.data["planned_grams"] == "20.00"
    assert response.data["capability_payload"]["quantity"] == quantity
    assert response.data["accepted_copies"] is None


def test_oversized_duration_is_rejected_without_mutating_the_job_or_audit(service_lab):
    job, manager, machine, pool = _printer_job(service_lab)
    client = authenticated_client(manager)

    rejected_estimate = _staff_action(client, job, "accept", estimated_minutes=2_147_483_648)
    assert rejected_estimate.status_code == 400, rejected_estimate.data
    job.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.PENDING
    assert not AuditLog.objects.filter(makerspace=job.makerspace, action="machine_service.accepted").exists()

    service_workflow.accept(job, manager, estimated_minutes=30)
    service_workflow.start(job, manager, role_scope.EXEMPT, machine_id=machine.pk, consumable_pool_id=pool.pk, planned_grams=20)
    rejected_actual = _staff_action(client, job, "complete", actual_minutes=2_147_483_648, actual_grams="12")
    assert rejected_actual.status_code == 400, rejected_actual.data
    job.refresh_from_db()
    pool.refresh_from_db()
    machine.refresh_from_db()
    assert (job.status, job.actual_minutes, job.reserved_grams) == (MachineServiceRequest.Status.IN_PROGRESS, 0, Decimal("20"))
    assert (machine.status, pool.remaining_grams) == (Machine.Status.RUNNING, Decimal("80"))
    assert not AuditLog.objects.filter(makerspace=job.makerspace, action="machine_service.completed").exists()


@pytest.mark.parametrize("retire", [False, True])
def test_pool_settlement_audits_equal_use_and_never_reopens_retired_stock(service_lab, retire):
    job, manager, machine, pool = _printer_job(service_lab)
    service_workflow.accept(job, manager, estimated_minutes=30)
    service_workflow.start(job, manager, role_scope.EXEMPT, machine_id=machine.pk, consumable_pool_id=pool.pk, planned_grams=20)
    if retire:
        retire_pool(pool, manager, reason="Retired while installed")
    actual = 12 if retire else 20
    service_workflow.complete(job, manager, actual_minutes=22, actual_grams=actual, consumptions=[])

    job.refresh_from_db()
    pool.refresh_from_db()
    machine.refresh_from_db()
    event = AuditLog.objects.get(action="machine_consumable_pool.reconcile", makerspace=job.makerspace)
    assert event.meta["reserved_before"] == "20.00"
    assert event.meta["reserved_after"] == "0.00"
    assert event.meta["actual_quantity"] == f"{actual}.00"
    assert event.meta["pool_unit"] == "grams"
    assert event.meta["released_quantity"] == "0.00"
    assert event.meta["remaining_before"] == event.meta["remaining_after"] == ("0.00" if retire else "80.00")
    assert event.meta.get("withdrawn") == ("8.00" if retire else None)
    assert event.meta["adjustment_id"] is None
    assert (pool.remaining_grams, job.actual_consumed_grams, job.reserved_grams) == (0 if retire else 80, actual, 0)
    assert machine.status == Machine.Status.IDLE
    released = AuditLog.objects.get(action="machine.status_changed", makerspace=job.makerspace, meta__new="idle")
    assert (released.target_id, released.meta["request_id"]) == (str(machine.pk), job.pk)


@pytest.mark.parametrize("action,terminal", [("complete", "completed"), ("fail", "failed"), ("cancel", "cancelled")])
def test_existing_print_job_releases_reservations_after_legacy_disable(service_lab, action, terminal):
    job, manager, machine, pool = _printer_job(service_lab)
    space = job.makerspace
    service_workflow.accept(job, manager, estimated_minutes=30)
    service_workflow.start(job, manager, role_scope.EXEMPT, machine_id=machine.pk, consumable_pool_id=pool.pk, planned_grams=20)
    with pytest.raises(ModuleInstallError, match="release service reservations"):
        uninstall_module(space, "printing")

    # 1.0.0 could clear Printing without checking the pool reservation.
    space.enabled_modules.remove("printing")
    space.save(update_fields=["enabled_modules"])
    with pytest.raises(ModuleInstallError, match="release service reservations"):
        uninstall_module(space, "machine_service")

    client = authenticated_client(manager)
    body = {"actual_minutes": 12, "actual_grams": "10", "consumptions": []}
    if action != "complete":
        body.update(percent_complete=50, reason="Ending existing work")
    response = _staff_action(client, job, action, **body)
    assert response.status_code == 200, response.data
    assert response.data["status"] == terminal
    job.refresh_from_db()
    machine.refresh_from_db()
    pool.refresh_from_db()
    assert (job.reserved_grams, pool.remaining_grams, machine.status) == (0, 90, Machine.Status.IDLE)
    if action == "complete":
        response = _staff_action(client, job, "collect")
        assert response.status_code == 200, response.data
        assert response.data["status"] == "collected"
    assert uninstall_module(space, "machine_service") == ["machine_service"]


def test_cancel_running_reconciles_material_and_returns_a_pending_historical_charge(service_lab):
    job, manager, machine, pool = _printer_job(service_lab)
    service_workflow.accept(job, manager, estimated_minutes=40)
    service_workflow.start(job, manager, role_scope.EXEMPT, machine_id=machine.pk, consumable_pool_id=pool.pk, planned_grams=20)
    payment = Payment.objects.create(
        makerspace=job.makerspace, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST, subject_id=job.pk,
        member=job.requester, amount=Decimal("12.00"), currency="usd", created_by=manager,
    )
    client = authenticated_client(manager)
    assert _staff_action(client, job, "cancel", reason="Collecting material").status_code == 400
    response = _staff_action(client, job, "cancel", reason="Change of plans", actual_minutes=15, percent_complete=25)
    assert response.status_code == 200, response.data
    assert response.data["status"] == "cancelled"
    for route in ("public-machine-service-status", "public-printer-service-status"):
        public_status = client.get(reverse(route, args=[job.public_token]))
        assert public_status.status_code == 200, public_status.data
        assert public_status.data["status"] == "cancelled"
    assert _staff_action(client, job, "cancel", reason="Duplicate").status_code == 409
    job.refresh_from_db()
    pool.refresh_from_db()
    machine.refresh_from_db()
    payment.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.CANCELLED and job.cancelled_at
    assert (job.actual_consumed_grams, job.reserved_grams, pool.remaining_grams) == (5, 0, 95)
    assert machine.status == Machine.Status.IDLE
    assert payment.status == Payment.Status.CANCELED
    audit = _event("machine_service.cancelled", job).meta
    assert (audit["old_status"], audit["percent_complete"], audit["actual_grams"]) == ("in_progress", 25, "5.00")
    assert "Change of plans" not in str(audit)
    printer_report = build_printer_service_report(job.makerspace_id).records
    assert printer_report[0]["cancelled_hours"] == 0.25
    assert printer_report[0]["consumed_grams"] == Decimal("5.00")


def test_cancel_accepted_marks_paid_history_for_refund_without_starting_machine(service_lab):
    job, manager, machine, _ = _printer_job(service_lab)
    service_workflow.accept(job, manager)
    payment = Payment.objects.create(
        makerspace=job.makerspace, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST, subject_id=job.pk,
        member=job.requester, amount=Decimal("12.00"), currency="usd", created_by=manager,
        status=Payment.Status.PAID_OFFLINE,
    )
    response = _staff_action(authenticated_client(manager), job, "cancel", reason="No longer needed")
    assert response.status_code == 200, response.data
    payment.refresh_from_db()
    machine.refresh_from_db()
    assert payment.status == Payment.Status.PAID_OFFLINE and payment.refund_due_at
    assert machine.status == Machine.Status.IDLE


def test_bucket_creation_and_reactivation_are_audited_and_status_noop_is_not(service_lab):
    space, actor, client, generic, _ = service_lab
    machine = Machine.objects.get(makerspace=space, machine_type=generic)
    body = {"machine_id": machine.pk, "title": "Cut"}
    assert client.post(endpoint(space), body, format="json").status_code == 201
    bucket = ServiceBucket.objects.get(machine=machine)
    created = AuditLog.objects.get(action="machine_service.bucket_created", makerspace=space)
    assert (created.target_id, created.actor_id, created.meta["is_active_before"]) == (str(bucket.pk), actor.pk, None)
    bucket.is_active = False
    bucket.save(update_fields=["is_active"])
    assert client.post(endpoint(space), body, format="json").status_code == 201
    assert AuditLog.objects.get(action="machine_service.bucket_reactivated", makerspace=space).meta["is_active_before"] is False
    services.set_status(machine, actor, Machine.Status.IDLE)
    assert not AuditLog.objects.filter(action="machine.status_changed", makerspace=space).exists()


def test_machine_creation_rolls_back_if_its_audit_cannot_be_written(service_lab, monkeypatch):
    space, _, _, generic, _ = service_lab
    client = authenticated_client(make_member("machine-create-manager", space))

    def refuse(*args, **kwargs):
        raise RuntimeError("Audit insert failed")

    monkeypatch.setattr("apps.admin_api.views_machines.audit.record", refuse)
    url = reverse("admin-machines", args=[space.pk])
    with pytest.raises(RuntimeError, match="Audit insert failed"):
        client.post(url, {"machine_type_id": generic.pk, "name": "Unrecorded machine"}, format="json")
    assert not Machine.objects.filter(makerspace=space, name="Unrecorded machine").exists()


def test_direct_and_job_consumption_audit_balances_read_under_the_stock_lock(service_lab):
    space, _, _, generic, _ = service_lab
    machine = Machine.objects.get(makerspace=space, machine_type=generic)
    manager = make_member("linked-stock-manager", space)
    stock = MachineConsumable.objects.create(
        machine=machine, measurement="grams", label="Shop supply", remaining=Decimal("15"),
    )

    log_consumption(machine, manager, stock, Decimal("5"))
    manual = _event("machine.consumption_logged", machine).meta
    assert (manual["remaining_before"], manual["remaining_after"]) == ("15.00", "10.00")

    job = MachineServiceRequest.objects.get(public_token=post_request(service_lab).data["public_token"])
    service_workflow.accept(job, manager)
    service_workflow.start(job, manager, role_scope.EXEMPT, machine_id=machine.pk)
    service_workflow.fail(job, manager, reason="Interrupted", actual_minutes=7, percent_complete=10,
                          consumptions=[{"machine_consumable_id": stock.pk, "quantity": "2.00"}])
    recorded = _event("machine_service.consumption_recorded", job).meta["consumptions"][0]
    assert (recorded["remaining_before"], recorded["remaining_after"], recorded["measurement"]) == ("10.00", "8.00", "grams")
    assert _event("machine_service.failed", job).meta["percent_complete"] == 10

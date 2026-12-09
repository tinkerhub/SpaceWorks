"""Allocation and reservation for the start transition."""

from django.db import transaction
from django.utils import timezone

from apps.machines import role_scope
from apps.machines.models import Machine, MachineServiceRequest, ServiceQueue
from apps.machines.service_errors import ServiceConsumptionInvalid, ServiceMachineUnavailable
from apps.machines.service_workflow_helpers import (
    _audit_transition,
    _locked_action_request,
    _minutes,
    _notify_after_commit,
    _plan_meta,
    _record_unpooled_plan,
    _require_available,
    _require_edge,
    _require_printer_start_inputs,
)
from apps.machines.services import write_machine_lifecycle


def start(service_request, actor, machine_scope, *, machine_id=None, estimated_minutes=None, consumable_pool_id=None, planned_grams=None, planned_quantity=None, authorize=None):
    with transaction.atomic():
        locked = _locked_action_request(service_request, authorize)
        if authorize is not None:
            machine_scope = role_scope.manage_scope_for(actor, locked.makerspace_id)
        _require_edge(locked, MachineServiceRequest.Status.IN_PROGRESS)
        before = _plan_meta(locked)
        previous_machine_id = locked.assigned_machine_id
        queue = None
        if locked.queue_id:
            queue = ServiceQueue.objects.select_for_update(of=("self",)).select_related("makerspace", "machine_type").get(pk=locked.queue_id)
            locked.queue = queue
        candidate_scope = role_scope.scope_q_for(
            machine_scope,
            machine_id_paths=("pk",),
            type_id_paths=("machine_type_id",),
        )
        if machine_id is None and queue and queue.allocation_policy == ServiceQueue.AllocationPolicy.FIRST_IDLE:
            machine = Machine.objects.select_for_update(of=("self",)).select_related("makerspace", "machine_type").filter(
                candidate_scope,
                makerspace_id=locked.makerspace_id, machine_type_id=queue.machine_type_id,
                is_active=True, status=Machine.Status.IDLE,
            ).order_by("id").first()
        elif machine_id is None:
            raise ServiceMachineUnavailable("A machine is required to start service.")
        else:
            machine = Machine.objects.select_for_update(of=("self",)).select_related("makerspace", "machine_type").filter(
                candidate_scope,
                pk=machine_id,
            ).first()
        if machine is None or machine.makerspace_id != locked.makerspace_id:
            raise ServiceMachineUnavailable("Machine is not available for this service request.")
        if locked.queue_id and machine.machine_type_id != queue.machine_type_id:
            raise ServiceMachineUnavailable("Machine is not compatible with this service queue.")
        bucket_machine = locked.bucket.machine if locked.bucket_id else None
        if bucket_machine is not None and machine.pk != bucket_machine.pk and machine.machine_type_id != bucket_machine.machine_type_id:
            raise ServiceMachineUnavailable("Machine is not the same type as the one this request was made for.")
        _require_available(machine)
        if locked.queue_id and queue.capacity is not None:
            active = MachineServiceRequest.objects.select_for_update().filter(queue=locked.queue, status=MachineServiceRequest.Status.IN_PROGRESS).count()
            if active >= queue.capacity:
                raise ServiceMachineUnavailable("Service queue capacity has been reached.")
        if estimated_minutes is not None:
            locked.estimated_minutes = _minutes(estimated_minutes, "estimated_minutes")
        _require_printer_start_inputs(locked, machine, consumable_pool_id, planned_grams)
        if consumable_pool_id is None and planned_grams is None and planned_quantity is not None:
            _record_unpooled_plan(locked, machine, planned_quantity)
        elif consumable_pool_id is not None or planned_grams is not None or planned_quantity is not None:
            if consumable_pool_id is None or (planned_grams is None) == (planned_quantity is None):
                raise ServiceConsumptionInvalid("A consumable pool and exactly one planned quantity must be supplied together.")
            from apps.machines.models import MachineConsumablePool
            from apps.machines.service_consumable_pools import reserve_for_request
            pool = MachineConsumablePool.objects.select_for_update(of=("self",)).filter(
                pk=consumable_pool_id, makerspace_id=locked.makerspace_id,
            ).first()
            if pool is None:
                raise ServiceConsumptionInvalid("Consumable pool is not available for this service request.")
            reserve_for_request(locked, actor, pool=pool,
                                planned_grams=planned_grams, planned_quantity=planned_quantity, machine=machine)
            locked.refresh_from_db(fields=[
                "run_consumable_pool", "metering_unit", "planned_quantity", "reserved_quantity",
                "planned_grams", "reserved_grams",
            ])
        locked.assigned_machine, locked.status, locked.handled_by, locked.started_at = machine, MachineServiceRequest.Status.IN_PROGRESS, actor, timezone.now()
        locked.run_machine_name = machine.name
        locked.run_machine_model = str((machine.type_payload or {}).get("model", ""))
        locked.run_estimated_minutes = locked.estimated_minutes
        locked.run_planned_grams = locked.planned_grams
        if locked.run_consumable_pool_id:
            pool = locked.run_consumable_pool
            locked.run_consumable_label, locked.run_consumable_material, locked.run_consumable_color = pool.label, pool.material, pool.color
        locked.save(update_fields=["assigned_machine", "status", "handled_by", "started_at", "estimated_minutes", "run_machine_name", "run_machine_model", "run_consumable_label", "run_consumable_material", "run_consumable_color", "run_estimated_minutes", "run_planned_grams", "metering_unit", "planned_quantity", "planned_grams", "updated_at"])
        write_machine_lifecycle(machine, actor, status=Machine.Status.RUNNING, request_id=locked.pk)
        _audit_transition(actor, locked, "assigned", extra={
            "machine_id": machine.pk, "previous_machine_id": previous_machine_id,
        })
        _audit_transition(actor, locked, "started", extra={
            "old_status": MachineServiceRequest.Status.ACCEPTED, "machine_id": machine.pk,
            "plan_before": before, "plan_after": _plan_meta(locked),
        })
        _notify_after_commit(locked, "started")
        return locked

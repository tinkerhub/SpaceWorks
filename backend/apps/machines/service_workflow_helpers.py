from django.core.exceptions import ValidationError
from django.db import transaction

from apps.audit import services as audit
from apps.makerspaces.platform import module_enabled
from apps.machines.models import Machine, MachineServiceRequest, ServiceBucket, ServiceQueue
from apps.machines.models_service_requests import machine_accepts_queued_requests
from apps.machines.service_emails import notify_service_status
from apps.machines.service_errors import ServiceConsumptionInvalid, ServiceInvalidTransition, ServiceMachineUnavailable
from apps.machines.printer_capabilities import is_printer_type, validate_service_payload
from apps.machines.service_request_policy import require_type_service, request_machine_type
from apps.makerspaces.guards import require_module_locked


_ALLOWED = {
    MachineServiceRequest.Status.PENDING: {MachineServiceRequest.Status.ACCEPTED, MachineServiceRequest.Status.REJECTED},
    MachineServiceRequest.Status.ACCEPTED: {MachineServiceRequest.Status.IN_PROGRESS, MachineServiceRequest.Status.CANCELLED},
    MachineServiceRequest.Status.IN_PROGRESS: {MachineServiceRequest.Status.COMPLETED, MachineServiceRequest.Status.FAILED, MachineServiceRequest.Status.CANCELLED},
    MachineServiceRequest.Status.COMPLETED: {MachineServiceRequest.Status.COLLECTED},
}


def _locked_submission_target(target):
    from apps.makerspaces.models import Makerspace

    # All submissions share the public wrapper's order, including self-hosts
    # where quota checks take no lock. Never trust a caller's cached ownership.
    if isinstance(target, ServiceQueue):
        makerspace_id = ServiceQueue.objects.values_list("makerspace_id", flat=True).get(pk=target.pk)
        Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace_id)
        queue = ServiceQueue.objects.select_for_update(of=("self",)).select_related("makerspace", "machine_type").get(pk=target.pk)
        if queue.makerspace_id != makerspace_id or queue.machine_type.makerspace_id not in (None, makerspace_id):
            raise ServiceMachineUnavailable("Service queue machine type is outside its makerspace.")
        return queue
    if isinstance(target, ServiceBucket):
        machine_id, makerspace_id = ServiceBucket.objects.values_list("machine_id", "machine__makerspace_id").get(pk=target.pk)
    else:
        machine_id = target.pk
        makerspace_id = Machine.objects.values_list("makerspace_id", flat=True).get(pk=machine_id)
    Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace_id)
    machine = Machine.objects.select_for_update(of=("self",)).select_related("makerspace", "machine_type").get(pk=machine_id)
    if machine.makerspace_id != makerspace_id or machine.machine_type.makerspace_id not in (None, makerspace_id):
        raise ServiceMachineUnavailable("Machine or machine type is outside its makerspace.")
    if isinstance(target, ServiceBucket):
        bucket = ServiceBucket.objects.select_for_update(of=("self",)).get(pk=target.pk)
        if bucket.machine_id != machine.pk:
            raise ServiceMachineUnavailable("Service bucket machine changed during submission.")
    return machine


def _locked_submission_machine(target):
    """Legacy helper retained with the common makerspace-first lock ordering."""
    return _locked_submission_target(target)


def _assert_submission_write_allowed(target):
    from apps.encryption.write_fence import assert_mapped_write_allowed
    if isinstance(target, ServiceQueue):
        makerspace_id = ServiceQueue.objects.only("makerspace_id").get(pk=target.pk).makerspace_id
    elif isinstance(target, ServiceBucket):
        makerspace_id = ServiceBucket.objects.values_list("machine__makerspace_id", flat=True).get(pk=target.pk)
    else:
        makerspace_id = Machine.objects.only("makerspace_id").get(pk=target.pk).makerspace_id
    assert_mapped_write_allowed(makerspace_id)


def _assert_request_write_allowed(service_request):
    from apps.encryption.write_fence import assert_mapped_write_allowed
    makerspace_id = MachineServiceRequest.objects.filter(pk=service_request.pk).values_list("makerspace_id", flat=True).get()
    assert_mapped_write_allowed(makerspace_id)
    return makerspace_id


def _locked_request(service_request):
    return MachineServiceRequest.objects.select_for_update(of=("self",)).select_related(
        "bucket__machine__machine_type", "queue__machine_type", "requester",
        "assigned_machine__machine_type", "run_consumable_pool",
    ).get(pk=service_request.pk)


def _locked_action_request(service_request, authorize, *, finishing=False):
    makerspace_id = _assert_request_write_allowed(service_request)
    makerspace = require_module_locked(makerspace_id, "machine_service", no_key=True)
    locked = _locked_request(service_request)
    if locked.makerspace_id != makerspace_id:
        raise ServiceMachineUnavailable("Service request changed makerspaces.")
    locked.makerspace = makerspace
    if authorize is not None:
        authorize()
    if not finishing and authorize is not None:
        require_type_service(makerspace, request_machine_type(locked))
    return locked


def _lock_assigned_machine(service_request):
    machine = Machine.objects.select_for_update().filter(
        pk=service_request.assigned_machine_id, makerspace_id=service_request.makerspace_id,
    ).first()
    if machine is None:
        raise ServiceMachineUnavailable("No machine is assigned to this service request.")
    return machine


def _release_queue_machine(machine, actor, request_id):
    from apps.machines.services import write_machine_lifecycle

    if machine.status == Machine.Status.RUNNING:
        write_machine_lifecycle(machine, actor, status=Machine.Status.IDLE, request_id=request_id)


def _require_available(machine):
    if not machine.is_active or machine.status != Machine.Status.IDLE:
        raise ServiceMachineUnavailable("Machine is not available for service requests.")


# A request aimed at one machine waits in that machine's queue while it is busy, the way a
# pooled queue holds work while every machine of its type is. Starting the job still needs
# the machine idle (`_require_available`).
def _require_queueable(machine):
    if not machine_accepts_queued_requests(machine):
        raise ServiceMachineUnavailable("Machine is not available for service requests.")


def _require_module(makerspace, *, locked=False):
    # `locked=True` re-reads the makerspace under `select_for_update` so a
    # concurrent uninstall cannot commit between this check and the create
    # (plan A8). The error shape is deliberately identical either way.
    if locked:
        from apps.makerspaces.models import Makerspace

        # Serialize configuration changes without blocking concurrent job audit
        # foreign-key checks while this submission waits for its target lock.
        makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
    if not module_enabled(makerspace, "machine_service"):
        raise ValidationError("Machine service is disabled for this makerspace.")


def _require_edge(service_request, next_status):
    if next_status not in _ALLOWED.get(service_request.status, set()):
        raise ServiceInvalidTransition(f"Cannot transition machine service request from {service_request.status} to {next_status}.")


def _minutes(value, field):
    if isinstance(value, bool):
        raise ServiceConsumptionInvalid(f"{field} must be a non-negative whole number.")
    try:
        parsed = int(value)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ServiceConsumptionInvalid(f"{field} must be a non-negative whole number.") from exc
    if parsed < 0 or str(value).strip() not in {str(parsed), f"{parsed}.0"}:
        raise ServiceConsumptionInvalid(f"{field} must be a non-negative whole number.")
    if parsed > 2_147_483_647:
        raise ServiceConsumptionInvalid(f"{field} exceeds the supported range.")
    return parsed


def _percent(value):
    parsed = _minutes(value, "percent_complete")
    if parsed > 100:
        raise ServiceConsumptionInvalid("percent_complete must be between 0 and 100.")
    return parsed


def _decimal(value, field):
    from decimal import Decimal, InvalidOperation
    try:
        parsed = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ServiceConsumptionInvalid(f"{field} must be numeric.") from exc
    if not parsed.is_finite():
        raise ServiceConsumptionInvalid(f"{field} must be finite.")
    return parsed


def _validate_capability_payload(machine_type, payload):
    try:
        validate_service_payload(machine_type, payload)
    except ValidationError as exc:
        raise ServiceConsumptionInvalid(exc.message_dict if hasattr(exc, "message_dict") else exc.messages[0]) from exc


def _require_printer_start_inputs(service_request, machine, consumable_pool_id, planned_grams):
    """A printer run must snapshot a real plan and compatible material at start."""
    if not is_printer_type(machine.machine_type):
        return
    if service_request.estimated_minutes <= 0:
        raise ServiceConsumptionInvalid("Printer service requires positive estimated_minutes before starting.")
    if consumable_pool_id is None or planned_grams is None:
        raise ServiceConsumptionInvalid("Printer service requires a consumable pool and planned grams before starting.")


def _audit_transition(actor, service_request, event, extra=None):
    meta = {"request_id": service_request.pk, "status": service_request.status, "estimated_minutes": service_request.estimated_minutes, "actual_minutes": service_request.actual_minutes}
    if extra:
        meta.update(extra)
    audit.record(actor, f"machine_service.{event}", makerspace=service_request.makerspace, target=service_request, meta=meta)


def _plan_meta(row):
    return {
        "estimated_minutes": row.estimated_minutes,
        "planned_grams": str(row.planned_grams),
        "planned_quantity": None if row.planned_quantity is None else str(row.planned_quantity),
        "metering_unit": row.metering_unit,
        "accepted_copies": row.accepted_copies,
    }


def _notify_after_commit(service_request, event):
    request_id = service_request.pk
    transaction.on_commit(lambda: notify_service_status(MachineServiceRequest.objects.select_related("bucket__machine__makerspace", "queue__makerspace").get(pk=request_id), event), robust=True)


def _record_unpooled_actual(service_request, *, actual_grams=None, actual_quantity=None):
    """Persist what a run without a consumable pool measured, so pricing reads it, not zero.

    Returns the fields set. A minutes type records only its unit: pricing reads actual_minutes.
    """
    from apps.machines.metering import MeteringUnit
    from apps.machines.type_settings import effective_metering_unit
    machine = service_request.assigned_machine
    if machine is None:
        return []
    unit = effective_metering_unit(machine.machine_type, service_request.makerspace_id)
    service_request.metering_unit = unit
    measured = actual_quantity if actual_quantity is not None else (actual_grams if unit == MeteringUnit.WEIGHT else None)
    if unit == MeteringUnit.MINUTES or measured is None:
        return ["metering_unit"]
    quantity = _decimal(measured, "actual_quantity")
    if quantity < 0:
        raise ServiceConsumptionInvalid("actual_quantity must be non-negative.")
    service_request.actual_consumed_quantity = quantity
    fields = ["metering_unit", "actual_consumed_quantity"]
    if unit == MeteringUnit.WEIGHT:
        service_request.actual_consumed_grams = quantity
        fields.append("actual_consumed_grams")
    return fields


def _record_unpooled_plan(service_request, machine, planned_quantity):
    """Keep a planned quantity given without a pool: a plan in the type's unit, nothing reserved."""
    from apps.machines.metering import MeteringUnit
    from apps.machines.type_settings import effective_metering_unit
    unit = effective_metering_unit(machine.machine_type, service_request.makerspace_id)
    if unit == MeteringUnit.MINUTES:
        raise ServiceConsumptionInvalid("A consumable pool and exactly one planned quantity must be supplied together.")
    quantity = _decimal(planned_quantity, "planned_quantity")
    if quantity < 0:
        raise ServiceConsumptionInvalid("planned_quantity must be non-negative.")
    service_request.metering_unit, service_request.planned_quantity = unit, quantity
    if unit == MeteringUnit.WEIGHT:
        service_request.planned_grams = quantity


def _failed_share(reserved, percent, unit):
    """The planned quantity a failed run used, rounded to whole items for count units."""
    from decimal import ROUND_HALF_UP, Decimal
    share = reserved * percent / 100
    if unit == "count":
        return share.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return share

"""Typed manual usage with job, machine and pool locks in workflow order."""

from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.encryption.write_fence import assert_mapped_write_allowed
from apps.machines.consumable_scope import pool_serves_machine
from apps.machines.metering import MeteringUnit, metering_unit_for_pool
from apps.machines.models import Machine, MachineConsumableAdjustment, MachineServiceRequest, MachineUsageEntry
from apps.machines.service_metering import _apply
from apps.machines.type_settings import effective_metering_unit
from apps.makerspaces.models import Makerspace


@transaction.atomic
def log_typed_manual_usage(machine, actor, *, duration_minutes, outcome, percent_complete, reason="", grams=0, quantity=None, metering_unit=None, pool=None, service_request=None, note="", price=None):
    from apps.machines.service_consumable_pools import _grams, _locked_pool, _validate_pool

    space_id = Machine.objects.values_list("makerspace_id", flat=True).get(pk=machine.pk)
    assert_mapped_write_allowed(space_id)
    if service_request is not None:
        Makerspace.objects.select_for_update(no_key=True).get(pk=space_id)
        service_request = MachineServiceRequest.objects.select_for_update(of=("self",)).select_related(
            "bucket", "queue",
        ).filter(pk=service_request.pk, makerspace_id=space_id).first()
        if service_request is None:
            raise ValidationError({"service_request": "Service request must belong to this makerspace."})
    machine = Machine.objects.select_for_update(of=("self",)).select_related("makerspace").get(pk=machine.pk, makerspace_id=space_id)
    if service_request is not None:
        if service_request.assigned_machine_id:
            matches_run = service_request.assigned_machine_id == machine.pk
        elif service_request.bucket_id:
            matches_run = service_request.bucket.machine_id == machine.pk
        else:
            matches_run = service_request.queue.machine_type_id == machine.machine_type_id
        if not matches_run:
            raise ValidationError({"service_request": "Service request is incompatible with this machine."})
    if not machine.is_active:
        raise ValidationError("Machine is retired.")
    if outcome not in {"success", "failed"}:
        raise ValidationError({"outcome": "Outcome must be success or failed."})
    if not isinstance(duration_minutes, int) or duration_minutes < 0:
        raise ValidationError({"duration_minutes": "Duration must be a non-negative whole number."})
    if not isinstance(percent_complete, int) or not 0 <= percent_complete <= 100:
        raise ValidationError({"percent_complete": "Percent must be between 0 and 100."})
    if outcome == "failed" and not str(reason).strip():
        raise ValidationError({"reason": "A failure reason is required."})
    grams = _grams(grams, "grams")
    quantity = grams if quantity is None else _grams(quantity, "quantity")
    if pool is not None:
        pool = _locked_pool(pool)
        if not pool.is_active:
            raise ValidationError({"consumable_pool": "Consumable pool is retired."})
        if not pool_serves_machine(pool, machine):
            raise ValidationError({"consumable_pool": "Consumable pool is incompatible with this machine."})
        _validate_pool(machine, pool)
    usage_unit = metering_unit or (metering_unit_for_pool(pool.unit) if pool else None) or effective_metering_unit(machine.machine_type, machine.makerspace_id)
    if usage_unit not in MeteringUnit.values:
        raise ValidationError({"metering_unit": "Unsupported metering unit."})
    if pool is not None and metering_unit_for_pool(pool.unit) != usage_unit:
        raise ValidationError({"metering_unit": "Consumable pool unit is incompatible with this metering unit."})
    if quantity and pool is None and (usage_unit == MeteringUnit.MINUTES or usage_unit != effective_metering_unit(machine.machine_type, machine.makerspace_id)):
        raise ValidationError({"consumable_pool": "A consumable pool is required when quantity is recorded."})
    entry = MachineUsageEntry.objects.create(
        machine=machine, hours=(Decimal(duration_minutes) * Decimal(percent_complete) / Decimal("6000")).quantize(Decimal("0.01")),
        source=MachineUsageEntry.Source.TYPED_MANUAL, service_request=service_request, consumable_pool=pool,
        duration_minutes=duration_minutes, outcome=outcome, percent_complete=percent_complete,
        reason=str(reason).strip(), consumed_grams=grams, note=str(note).strip(), logged_by=actor,
        metering_unit=usage_unit, consumed_quantity=quantity, price=price,
    )
    if quantity and pool is not None:
        _apply(pool, actor, kind=MachineConsumableAdjustment.Kind.MANUAL, delta=-quantity, usage_entry=entry, service_request=service_request, reason=reason, metering_unit=usage_unit)
    audit.record(
        actor, "machine.typed_usage_logged", makerspace=machine.makerspace, target=entry,
        meta={"machine_id": machine.pk, "usage_entry_id": entry.pk, "duration_minutes": duration_minutes,
              "request_id": getattr(service_request, "pk", None), "percent_complete": percent_complete,
              "outcome": outcome, "grams": str(grams), "quantity": str(quantity), "metering_unit": usage_unit, "price": None if price is None else str(price)},
    )
    return entry

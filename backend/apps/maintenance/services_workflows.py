from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import record
from apps.maintenance.exceptions import InactiveMaintenanceSchedule, StaleMaintenanceOccurrence
from apps.maintenance.idempotency import log_submission, occurrence_completed, replay_log
from apps.maintenance.models import MaintenanceLog, MaintenanceSchedule
from apps.maintenance.notifications import notify_maintenance_lifecycle
from apps.payments.models import MakerspacePaymentSettings
from apps.maintenance.services_shared import (
    apply_idle_transition,
    clean_date,
    clean_interval,
    clean_text,
    ensure_idle_transition,
    lock_machine,
    prepare_machine,
    validate_log_values,
)


def _append_log(machine, actor, values, *, submission=None):
    currency = ""
    if values["cost"] is not None:
        currency = MakerspacePaymentSettings.for_makerspace(machine.makerspace).default_currency
    log = MaintenanceLog.objects.create(
        machine=machine,
        performed_by=actor,
        cost_currency=currency,
        **values,
    )
    metadata = {"machine_id": machine.pk}
    if submission:
        metadata.update({"reactive": True, **submission})
    if values["cost"] is not None:
        metadata["after"] = {"cost": str(values["cost"]), "currency": currency}
        metadata["cost"] = str(values["cost"])
    record(
        actor,
        "maintenance.logged",
        makerspace=machine.makerspace,
        target=log,
        meta=metadata,
    )
    return log


@transaction.atomic
def log_maintenance(
    machine, *, actor, summary, performed_at=None, cost=None,
    parts_note="", set_idle=False, idempotency_key=None,
):
    machine = lock_machine(machine)
    prepare_machine(machine, actor, manage=False)
    submission = log_submission(summary, performed_at, cost, parts_note, set_idle, key=idempotency_key)
    existing = replay_log(machine, actor, submission)
    if existing is not None:
        return existing
    ensure_idle_transition(machine, set_idle)
    values = validate_log_values(
        summary=summary, performed_at=performed_at, cost=cost,
        parts_note=parts_note,
    )
    log = _append_log(machine, actor, values, submission=submission)
    if set_idle:
        apply_idle_transition(machine, actor)
    notify_maintenance_lifecycle(log, "logged")
    return log


@transaction.atomic
def create_schedule(machine, *, actor, description, interval_days, next_due):
    machine = lock_machine(machine)
    prepare_machine(machine, actor, manage=True)
    schedule = MaintenanceSchedule.objects.create(
        machine=machine,
        description=clean_text(description, "description"),
        interval_days=clean_interval(interval_days),
        next_due=_schedule_date(next_due),
        created_by=actor,
    )
    record(
        actor, "maintenance.schedule_created",
        makerspace=machine.makerspace, target=schedule,
        meta={
            "machine_id": machine.pk, "interval_days": schedule.interval_days,
            "after": _schedule_snapshot(schedule),
        },
    )
    notify_maintenance_lifecycle(schedule, "schedule_created")
    return schedule


@transaction.atomic
def update_schedule(schedule, *, actor, **changes):
    machine = lock_machine(schedule.machine)
    prepare_machine(machine, actor, manage=True)
    schedule = MaintenanceSchedule.objects.select_for_update().get(
        pk=schedule.pk, machine=machine,
    )
    allowed = {"description", "interval_days", "next_due"}
    unknown = sorted(set(changes) - allowed)
    if unknown:
        raise ValidationError({name: "This field cannot be changed." for name in unknown})
    if not schedule.is_active:
        raise InactiveMaintenanceSchedule("Maintenance schedule is inactive.")
    before = _schedule_snapshot(schedule)
    previous_description = schedule.description
    if "description" in changes:
        schedule.description = clean_text(changes["description"], "description")
    if "interval_days" in changes:
        schedule.interval_days = clean_interval(changes["interval_days"])
    if "next_due" in changes:
        schedule.next_due = _schedule_date(changes["next_due"])
    after = _schedule_snapshot(schedule)
    description_changed = previous_description != schedule.description
    if before != after or description_changed:
        schedule.save(update_fields=[*changes.keys(), "updated_at"])
        record(
            actor, "maintenance.schedule_updated",
            makerspace=machine.makerspace, target=schedule,
            meta={
                "changed_fields": sorted(changes), "description_changed": description_changed,
                "before": before, "after": after,
            },
        )
        notify_maintenance_lifecycle(schedule, "schedule_updated")
    return schedule


@transaction.atomic
def deactivate_schedule(schedule, *, actor):
    machine = lock_machine(schedule.machine)
    prepare_machine(machine, actor, manage=True)
    schedule = MaintenanceSchedule.objects.select_for_update().get(
        pk=schedule.pk, machine=machine,
    )
    if not schedule.is_active:
        return schedule
    before = _schedule_snapshot(schedule)
    schedule.is_active = False
    schedule.save(update_fields=["is_active", "updated_at"])
    record(
        actor, "maintenance.schedule_deactivated",
        makerspace=machine.makerspace, target=schedule,
        meta={"machine_id": machine.pk, "before": before, "after": _schedule_snapshot(schedule)},
    )
    notify_maintenance_lifecycle(schedule, "schedule_deactivated")
    return schedule


@transaction.atomic
def complete_due(
    schedule, *, actor, summary, performed_at=None, cost=None,
    parts_note="", set_idle=False, idempotency_key=None, expected_due=None,
):
    if expected_due is not None:
        expected_due = _schedule_date(expected_due)
    machine = lock_machine(schedule.machine)
    prepare_machine(machine, actor, manage=True)
    schedule = MaintenanceSchedule.objects.select_for_update().get(
        pk=schedule.pk, machine=machine,
    )
    submission = log_submission(
        summary, performed_at, cost, parts_note, set_idle,
        key=idempotency_key, expected_due=expected_due,
    )
    existing = replay_log(machine, actor, submission, schedule=schedule)
    if existing is not None:
        return existing
    if not schedule.is_active:
        raise InactiveMaintenanceSchedule("Maintenance schedule is inactive.")
    if expected_due is not None and (
        schedule.next_due != expected_due or occurrence_completed(schedule, expected_due)
    ):
        raise StaleMaintenanceOccurrence()
    ensure_idle_transition(machine, set_idle)
    values = validate_log_values(
        summary=summary, performed_at=performed_at, cost=cost,
        parts_note=parts_note,
    )
    old_due = schedule.next_due
    log = _append_log(machine, actor, values)
    schedule.next_due = old_due + timedelta(days=schedule.interval_days)
    schedule.save(update_fields=["next_due", "updated_at"])
    record(
        actor, "maintenance.schedule_completed",
        makerspace=machine.makerspace, target=schedule,
        meta={
            "log_id": log.pk,
            "old_next_due": old_due.isoformat(),
            "new_next_due": schedule.next_due.isoformat(),
            "interval_days": schedule.interval_days,
            **submission,
        },
    )
    if set_idle:
        apply_idle_transition(machine, actor)
    notify_maintenance_lifecycle(
        schedule, "schedule_completed", log_id=log.pk
    )
    return log


def _schedule_snapshot(schedule):
    return {
        "next_due": schedule.next_due.isoformat(),
        "interval_days": schedule.interval_days,
        "is_active": schedule.is_active,
    }


def overdue_schedules(queryset=None, *, today=None):
    queryset = queryset if queryset is not None else MaintenanceSchedule.objects.all()
    today = timezone.localdate() if today is None else today
    return queryset.filter(is_active=True, next_due__lt=today).order_by(
        "next_due", "id",
    )


def _schedule_date(value):
    if isinstance(value, date) and not hasattr(value, "hour"):
        return value
    return clean_date(value)

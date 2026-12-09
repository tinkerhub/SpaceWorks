import hashlib
import json

from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.maintenance.models import MaintenanceLog


def log_submission(summary, performed_at, cost, parts_note, set_idle, *, expected_due=None, key=None):
    if key is None:
        return {}
    payload = [summary, str(performed_at or ""), str(cost if cost is not None else ""), parts_note, set_idle]
    if expected_due is not None:
        payload.append(expected_due.isoformat())
    fingerprint = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
    return {
        "idempotency_key": str(key),
        "fingerprint": fingerprint,
    }


def replay_log(machine, actor, submission, *, schedule=None):
    if not submission:
        return None
    action = "maintenance.logged" if schedule is None else "maintenance.schedule_completed"
    events = AuditLog.objects.filter(
        actor=actor, makerspace_id=machine.makerspace_id, action=action,
        meta__idempotency_key=submission["idempotency_key"],
    )
    if schedule is None:
        events = events.filter(meta__machine_id=machine.pk, meta__reactive=True)
    else:
        events = events.filter(target_type=schedule._meta.label_lower, target_id=str(schedule.pk))
    event = events.values("target_id", "meta").first()
    if event is None:
        return None
    if event["meta"]["fingerprint"] != submission["fingerprint"]:
        raise ValidationError({"idempotency_key": "This key was used for a different maintenance submission."})
    log_id = event["target_id"] if schedule is None else event["meta"]["log_id"]
    return MaintenanceLog.objects.get(pk=log_id, machine=machine)


def occurrence_completed(schedule, due):
    return AuditLog.objects.filter(
        makerspace_id=schedule.machine.makerspace_id,
        action="maintenance.schedule_completed", target_type=schedule._meta.label_lower,
        target_id=str(schedule.pk), meta__old_next_due=due.isoformat(),
    ).exists()

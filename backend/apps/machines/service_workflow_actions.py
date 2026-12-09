"""The sole state-transition authority for machine service requests."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.machines import role_scope
from apps.makerspaces import limits
from apps.machines.models import MachineServiceRequest, ServiceQueue, get_or_create_default_bucket
from apps.machines.printer_capabilities import is_printer_type
from apps.machines.service_consumption import debit_consumptions
from apps.machines.service_request_policy import require_type_service, request_machine_type
# Re-exported: payment recording and reprints moved out for the file-size ceiling.
from apps.machines.service_workflow_followups import create_reprint, record_manual_payment  # noqa: F401
from apps.machines.service_workflow_start import start  # noqa: F401
from apps.machines.service_errors import ServiceConsumptionInvalid, ServiceMachineUnavailable
from apps.machines.service_workflow_helpers import (
    _assert_submission_write_allowed,
    _audit_transition,
    _decimal,
    _failed_share,
    _lock_assigned_machine,
    _locked_action_request,
    _locked_submission_machine,
    _locked_submission_target,
    _minutes,
    _notify_after_commit,
    _percent,
    _plan_meta,
    _record_unpooled_actual,
    _release_queue_machine,
    _require_edge,
    _require_module,
    _require_queueable,
    _validate_capability_payload,
)


def submit(bucket_or_machine, requester, *, requester_name, contact_email, contact_phone, title, description="", source_link="", actor=None, member=None, capability_payload=None, retry=None, authorize=None):
    """Create a pending legacy bucket request or unassigned pooled request."""
    with transaction.atomic():
        _assert_submission_write_allowed(bucket_or_machine)
        target = _locked_submission_target(bucket_or_machine) if isinstance(bucket_or_machine, ServiceQueue) else _locked_submission_machine(bucket_or_machine)
        makerspace = target.makerspace
        _require_module(makerspace, locked=True)
        if authorize is not None:
            authorize(target)
            require_type_service(makerspace, target.machine_type)
        if retry is not None and (existing := retry.find()) is not None:
            if authorize is not None and not role_scope.covers_service_request(actor, existing):
                raise NotFound()
            return existing
        payload = capability_payload or {}
        _validate_capability_payload(target.machine_type, payload)
        limits.check_quota(makerspace, "machine_service_open", adding=1, no_key=True)
        limits.check_quota(makerspace, "machine_service_submit", adding=1, no_key=True)
        if isinstance(target, ServiceQueue):
            if not target.is_active:
                raise ServiceMachineUnavailable("Service queue is inactive.")
            bucket, queue, assigned = None, target, None
        else:
            # Queued, not refused, while the machine is busy; `start` waits for it to idle.
            _require_queueable(target)
            bucket = get_or_create_default_bucket(target, makerspace=makerspace, actor=actor)
            queue, assigned = None, target
        service_request = MachineServiceRequest.objects.create(
            bucket=bucket, queue=queue, makerspace=makerspace, requester=requester, member=member,
            requester_name=(requester_name or "").strip(), contact_email=(contact_email or "").strip(),
            contact_phone=(contact_phone or "").strip(), title=(title or "").strip(),
            description=(description or "").strip(), source_link=(source_link or "").strip(),
            capability_payload=payload, assigned_machine=assigned,
            **(retry.fields() if retry is not None else {}),
        )
        _audit_transition(actor, service_request, "submitted", extra={
            "old_status": None, "machine_id": service_request.assigned_machine_id,
            "bucket_id": service_request.bucket_id, "queue_id": service_request.queue_id,
            "requested_copies": payload.get("quantity"), "requested_grams": payload.get("estimated_grams"),
        })
        _notify_after_commit(service_request, "submitted")
        return service_request


def accept(service_request, actor, *, estimated_minutes=None, planned_grams=None, accepted_copies=None, note="", authorize=None):
    with transaction.atomic():
        locked = _locked_action_request(service_request, authorize)
        _require_edge(locked, MachineServiceRequest.Status.ACCEPTED)
        before = _plan_meta(locked)
        payload = locked.capability_payload or {}
        if estimated_minutes is not None:
            locked.estimated_minutes = _minutes(estimated_minutes, "estimated_minutes")
        if planned_grams is not None:
            grams = _decimal(planned_grams, "planned_grams")
            if grams < 0:
                raise ServiceConsumptionInvalid("planned_grams must be non-negative.")
            locked.planned_grams = grams
        if is_printer_type(request_machine_type(locked)):
            requested = payload.get("quantity", 1)
            if accepted_copies is not None:
                copies = _minutes(accepted_copies, "accepted_copies")
                if type(requested) is not int or not 1 <= copies <= requested:
                    raise ServiceConsumptionInvalid("Accepted copies must be between one and the requested copy count.")
                locked.accepted_copies = copies
            elif type(requested) is int and 1 <= requested <= 2_147_483_647:
                # The proposal lives in JSON and legacy clients could exceed the new column's range.
                locked.accepted_copies = requested
        elif accepted_copies is not None:
            raise ServiceConsumptionInvalid("Accepted copies apply only to printer requests.")
        if note:
            locked.reason = str(note).strip()
        locked.status, locked.handled_by, locked.accepted_by, locked.accepted_at = MachineServiceRequest.Status.ACCEPTED, actor, actor, timezone.now()
        locked.save(update_fields=["status", "handled_by", "accepted_by", "accepted_at", "estimated_minutes", "planned_grams", "accepted_copies", "reason", "updated_at"])
        _audit_transition(actor, locked, "accepted", extra={
            "old_status": MachineServiceRequest.Status.PENDING, "requested_grams": payload.get("estimated_grams"),
            "plan_before": before, "plan_after": _plan_meta(locked),
        })
        _notify_after_commit(locked, "accepted")
        return locked


def reject(service_request, actor, *, reason, authorize=None):
    with transaction.atomic():
        if not str(reason or "").strip():
            raise ServiceConsumptionInvalid("A rejection reason is required.")
        locked = _locked_action_request(service_request, authorize, finishing=True)
        _require_edge(locked, MachineServiceRequest.Status.REJECTED)
        locked.status, locked.handled_by, locked.reason = MachineServiceRequest.Status.REJECTED, actor, str(reason).strip()
        locked.save(update_fields=["status", "handled_by", "reason", "updated_at"])
        _audit_transition(actor, locked, "rejected", extra={"old_status": MachineServiceRequest.Status.PENDING})
        _notify_after_commit(locked, "rejected")
        return locked


def complete(service_request, actor, *, actual_minutes, consumptions, actual_grams=None, actual_quantity=None, authorize=None):
    with transaction.atomic():
        from apps.machines.service_payments import create_counter_charge, create_for_completed_request, requires_counter_settlement
        from apps.payments.availability import online_payments_enabled
        locked = _locked_action_request(service_request, authorize, finishing=True)
        _require_edge(locked, MachineServiceRequest.Status.COMPLETED)
        usage_before = _run_usage(locked)
        machine = _lock_assigned_machine(locked)
        minutes = _minutes(actual_minutes, "actual_minutes")
        debit_consumptions(locked, actor, consumptions, outcome="completed")
        if locked.run_consumable_pool_id:
            from apps.machines.service_consumable_pools import reconcile_request
            reconcile_request(locked, actor, actual_grams=locked.planned_grams if actual_grams is None else actual_grams,
                              actual_quantity=actual_quantity)
            locked.refresh_from_db(fields=["reserved_grams", "reserved_quantity", "actual_consumed_quantity", "actual_consumed_grams", "metering_unit"])
        locked.actual_minutes = minutes
        measured = [] if locked.run_consumable_pool_id else _record_unpooled_actual(locked, actual_grams=actual_grams, actual_quantity=actual_quantity)
        locked.status, locked.handled_by, locked.completed_at = MachineServiceRequest.Status.COMPLETED, actor, timezone.now()
        locked.save(update_fields=["status", "handled_by", "actual_minutes", "completed_at", "updated_at", *measured])
        _release_queue_machine(machine, actor, locked.pk)
        _audit_transition(actor, locked, "completed", extra=_run_outcome(
            locked, MachineServiceRequest.Status.IN_PROGRESS, usage_before,
        ))
        _notify_after_commit(locked, "completed")
        # Never-block: payment work must never roll back a valid completion. Resolving the
        # regime reads makerspace payment settings, so it can raise -- and it used to run
        # before the save and outside every guard, which took the whole completion down with
        # it. On failure fall through to create_for_completed_request(), which repeats this
        # same check inside its own try/atomic and no-ops safely.
        try:
            counter_settlement = requires_counter_settlement(locked) or not online_payments_enabled(
                locked.makerspace, "machines"
            )
        except Exception:
            counter_settlement = False
        if counter_settlement:
            # Never-block, but never silent: a failure is logged and audited as
            # `machine_service_request.charge_failed` (see service_payments).
            create_counter_charge(locked, actor)
        else:
            create_for_completed_request(locked, actor)
        return locked


def fail(service_request, actor, *, reason, percent_complete, actual_minutes, consumptions, actual_grams=None, actual_quantity=None, authorize=None):
    return _end_without_completion(
        service_request, actor, MachineServiceRequest.Status.FAILED, reason=reason,
        percent_complete=percent_complete, actual_minutes=actual_minutes, consumptions=consumptions,
        actual_grams=actual_grams, actual_quantity=actual_quantity, authorize=authorize,
    )


def cancel(service_request, actor, *, reason, percent_complete=None, actual_minutes=None, consumptions=None, actual_grams=None, actual_quantity=None, authorize=None):
    return _end_without_completion(
        service_request, actor, MachineServiceRequest.Status.CANCELLED, reason=reason,
        percent_complete=percent_complete, actual_minutes=actual_minutes, consumptions=consumptions,
        actual_grams=actual_grams, actual_quantity=actual_quantity, authorize=authorize,
    )


def _end_without_completion(service_request, actor, next_status, *, reason, percent_complete, actual_minutes, consumptions, actual_grams, actual_quantity, authorize):
    with transaction.atomic():
        if not str(reason or "").strip():
            raise ServiceConsumptionInvalid("A reason is required.")
        locked = _locked_action_request(service_request, authorize, finishing=True)
        _require_edge(locked, next_status)
        previous = locked.status
        usage_before = _run_usage(locked)
        running = previous == MachineServiceRequest.Status.IN_PROGRESS
        if not running and (consumptions or any(value is not None for value in (
            actual_minutes, percent_complete, actual_grams, actual_quantity,
        ))):
            raise ServiceConsumptionInvalid("Only a running job can record usage on cancellation.")
        locked.reason = str(reason).strip()
        measured = _settle_stopped_run(
            locked, actor, next_status, actual_minutes=actual_minutes, percent_complete=percent_complete,
            consumptions=consumptions, actual_grams=actual_grams, actual_quantity=actual_quantity,
        ) if running else []
        timestamp = "failed_at" if next_status == MachineServiceRequest.Status.FAILED else "cancelled_at"
        setattr(locked, timestamp, timezone.now())
        locked.status, locked.handled_by = next_status, actor
        locked.save(update_fields=["status", "handled_by", "actual_minutes", "fail_percent_complete", "reason", timestamp, "updated_at", *measured])
        if next_status == MachineServiceRequest.Status.CANCELLED:
            _release_cancelled_charge(locked, actor)
        _audit_transition(actor, locked, next_status, extra=_run_outcome(locked, previous, usage_before))
        _notify_after_commit(locked, next_status)
        return locked


def _release_cancelled_charge(row, actor):
    # Normally billing begins at completion. Historical imports can have an earlier charge.
    from apps.payments.models import Payment
    from apps.payments.refunds import release_for_cancelled_subject

    release_for_cancelled_subject(
        makerspace=row.makerspace, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST,
        subject_id=row.pk, actor=actor, reason="machine_service_cancelled",
    )


def _settle_stopped_run(locked, actor, outcome, *, actual_minutes, percent_complete, consumptions, actual_grams, actual_quantity):
    machine = _lock_assigned_machine(locked)
    locked.actual_minutes = _minutes(actual_minutes, "actual_minutes")
    locked.fail_percent_complete = _percent(percent_complete)
    debit_consumptions(locked, actor, [] if consumptions is None else consumptions, outcome=outcome)
    if locked.run_consumable_pool_id:
        from apps.machines.service_consumable_pools import reconcile_request
        if locked.reserved_quantity is not None and locked.metering_unit != "weight":
            expected_quantity = _failed_share(locked.reserved_quantity, locked.fail_percent_complete, locked.metering_unit)
            reconcile_request(locked, actor,
                              actual_quantity=expected_quantity if actual_quantity is None else actual_quantity, reason=locked.reason)
        else:
            # The generic console sends actual_quantity for every unit, grams included.
            measured = actual_grams if actual_grams is not None else actual_quantity
            expected = locked.planned_grams * locked.fail_percent_complete / 100
            reconcile_request(locked, actor, actual_grams=expected if measured is None else measured, reason=locked.reason)
        locked.refresh_from_db(fields=["reserved_grams", "reserved_quantity", "actual_consumed_quantity", "actual_consumed_grams", "metering_unit"])
    measured = [] if locked.run_consumable_pool_id else _record_unpooled_actual(locked, actual_grams=actual_grams, actual_quantity=actual_quantity)
    _release_queue_machine(machine, actor, locked.pk)
    return measured


def _run_usage(row):
    return {
        "actual_minutes": row.actual_minutes,
        "percent_complete": row.fail_percent_complete,
        "actual_grams": str(row.actual_consumed_grams),
        "actual_quantity": row.actual_minutes if row.metering_unit == "minutes" else (
            None if row.actual_consumed_quantity is None else str(row.actual_consumed_quantity)
        ),
        "metering_unit": row.metering_unit,
    }


def _run_outcome(row, prior_status, usage_before):
    return {
        "old_status": prior_status, "machine_id": row.assigned_machine_id,
        "usage_before": usage_before, **_run_usage(row),
    }


def collect(service_request, actor, *, authorize=None):
    with transaction.atomic():
        locked = _locked_action_request(service_request, authorize, finishing=True)
        _require_edge(locked, MachineServiceRequest.Status.COLLECTED)
        locked.status, locked.handled_by, locked.collected_by, locked.collected_at = MachineServiceRequest.Status.COLLECTED, actor, actor, timezone.now()
        locked.save(update_fields=["status", "handled_by", "collected_by", "collected_at", "updated_at"])
        _audit_transition(actor, locked, "collected", extra={"old_status": MachineServiceRequest.Status.COMPLETED})
        _notify_after_commit(locked, "collected")
        return locked

from collections import Counter
from uuid import UUID

from django.core import signing
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.audit.models import AuditLog
from apps.events.checkin_policy import reported_time_is_valid, sync_is_open, window_for
from apps.events.checkin_tokens import read_lease
from apps.events.exceptions import (
    CheckInLeaseExpired,
    DuplicateCheckInOperation,
    EventInvalidTransition,
)
from apps.events.models import Event, EventCheckInEvent, EventCheckInStationCredential, EventRegistration
from apps.events.organizer_authority import can_manage_event
from apps.events.station_revocation import session_revoked
from apps.makerspaces.guards import require_feature_locked, require_module_locked
from apps.tenant_migration.gate_runtime import assert_write_allowed
from apps.events.services_checkin import mark_attended_with_event


def validated_lease(
    token,
    event,
    *,
    kind,
    actor=None,
    session_id=None,
    station_version=None,
):
    try:
        lease = read_lease(token)
    except (signing.BadSignature, TypeError, ValueError, KeyError):
        raise AuthenticationFailed("Invalid check-in lease.") from None
    expected = (
        lease.get("kind") == kind
        and lease.get("event_id") == event.pk
        and lease.get("makerspace_id") == event.makerspace_id
        and lease.get("actor_id") == (actor.pk if actor is not None else None)
        and lease.get("station_version") == station_version
        and (session_id is None or lease.get("lease_id") == str(session_id))
    )
    if not expected:
        raise PermissionDenied("Check-in lease authority changed.")
    if not sync_is_open(lease):
        raise CheckInLeaseExpired()
    return lease


@transaction.atomic
def synchronize(
    event,
    operations,
    *,
    lease,
    actor,
    source,
    session_id,
    station_version=None,
):
    from apps.events import services

    assert_write_allowed(event.makerspace_id)
    event = services._locked_event(event.pk)
    require_module_locked(event.makerspace_id, "events", no_key=True)
    require_feature_locked(event.makerspace_id, "events.offline_checkin")
    if actor is not None:
        if not can_manage_event(actor, event):
            raise PermissionDenied("Event authority changed.")
    elif not EventCheckInStationCredential.objects.select_for_update().filter(
        event=event, is_enabled=True, version=station_version,
    ).exists() or session_revoked(event, session_id, station_version):
        raise PermissionDenied("Invalid station session.")

    window = window_for(event)
    if (
        lease["scan_opens_at"] != window.opens_at.isoformat()
        or lease["scan_closes_at"] != window.closes_at.isoformat()
        or lease["sync_deadline"] != window.sync_deadline.isoformat()
        or not sync_is_open(lease)
    ):
        raise CheckInLeaseExpired("The check-in window changed or the lease expired.")

    results = []
    for item in operations:
        operation_id = item["operation_id"]
        prior = _conflict_receipt(event, operation_id)
        if prior is not None:
            same_authority = prior.actor_id == getattr(actor, "pk", None) and (
                actor is not None or prior.meta["session_id"] == str(session_id)
            )
            outcome = prior.meta["outcome"] if same_authority else "duplicate_operation"
            results.append({"operation_id": operation_id, "outcome": outcome})
            continue
        result = _process(
            event, item, lease=lease, actor=actor, source=source,
            session_id=session_id, station_version=station_version,
        )
        if result["outcome"] not in {"applied", "duplicate_operation"}:
            services._audit(
                event, actor, "event.checkin_operation_refused", event,
                {
                    "operation_id": str(operation_id), "outcome": result["outcome"],
                    "session_id": str(session_id), "station_version": station_version,
                },
            )
        results.append(result)

    if actor is not None and not can_manage_event(actor, event):
        raise PermissionDenied("Event authority changed.")
    counts = Counter(result["outcome"] for result in results)
    services._audit(
        event,
        actor,
        "event.checkin_sync_processed",
        event,
        {
            "lease_id": lease["lease_id"],
            "station_version": station_version,
            "operation_count": len(results),
            "outcomes": dict(sorted(counts.items())),
        },
    )
    return {"recorded_at": timezone.now(), "results": results}


def _process(event, item, *, lease, actor, source, session_id, station_version):
    operation_id = item["operation_id"]
    base = {"operation_id": operation_id}
    if EventCheckInEvent.objects.filter(
        makerspace_id=event.makerspace_id,
        operation_id=operation_id,
    ).exists():
        return {**base, "outcome": "duplicate_operation"}
    if event.status not in (Event.Status.PUBLISHED, Event.Status.COMPLETED):
        return {**base, "outcome": "event_unavailable"}
    if not reported_time_is_valid(item["reported_occurred_at"], lease):
        return {**base, "outcome": "outside_window"}
    try:
        token = UUID(str(item["checkin_token"]))
    except (TypeError, ValueError, AttributeError):
        return {**base, "outcome": "invalid_token"}
    registration = EventRegistration.objects.filter(
        event=event,
        checkin_token=token,
    ).first()
    if registration is None:
        return {**base, "outcome": "invalid_token"}
    if registration.status == EventRegistration.Status.ATTENDED:
        return {**base, "outcome": "already_attended"}
    if registration.status != EventRegistration.Status.REGISTERED:
        return {**base, "outcome": "registration_changed"}
    try:
        updated, check_in = mark_attended_with_event(
            registration,
            actor=actor,
            source=source,
            operation_id=operation_id,
            attended_at=item["reported_occurred_at"],
            session_id=session_id,
            station_version=station_version,
        )
    except DuplicateCheckInOperation:
        return {**base, "outcome": "duplicate_operation"}
    except IntegrityError as exc:
        # With the event and registration locked, the remaining expected race is the
        # globally unique operation UUID. Do not query another tenant to prove that
        # collision: the uniform idempotent outcome reveals no cross-tenant row.
        if not _operation_id_conflict(exc):
            raise
        return {**base, "outcome": "duplicate_operation"}
    except EventInvalidTransition:
        fresh_event = Event.objects.only("status").get(pk=event.pk)
        if fresh_event.status not in (Event.Status.PUBLISHED, Event.Status.COMPLETED):
            return {**base, "outcome": "event_unavailable"}
        fresh = EventRegistration.objects.filter(pk=registration.pk).first()
        if fresh and fresh.status == EventRegistration.Status.ATTENDED:
            return {**base, "outcome": "already_attended"}
        return {**base, "outcome": "registration_changed"}
    return {
        **base,
        "outcome": "applied",
        "registration_id": updated.pk,
        "attended_at": check_in.attended_at,
    }


def _conflict_receipt(event, operation_id):
    return AuditLog.objects.filter(
        makerspace_id=event.makerspace_id, action="event.checkin_operation_refused",
        target_type=event._meta.label_lower, target_id=str(event.pk),
        meta__operation_id=str(operation_id),
    ).first()


def _operation_id_conflict(exc):
    cause = exc.__cause__
    if getattr(cause, "sqlstate", None) != "23505":
        return False
    table = EventCheckInEvent._meta.db_table
    if cause.diag.table_name != table:
        return False
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, table)
    constraint = constraints.get(cause.diag.constraint_name, {})
    return constraint.get("unique") and constraint.get("columns") == ["operation_id"]

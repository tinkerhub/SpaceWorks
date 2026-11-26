"""Read-only answers about what a series schedule change would do.

Two callers share these: ``services_series._update_series`` (which must decide whether a
save really changes the schedule) and the schedule-change preview endpoint (which tells
staff, before they save, how many dates and registrations the change would cancel).
"""

from django.utils import timezone
from rest_framework import serializers

from apps.events.models import Event, EventRegistration, EventSeries
from apps.events.services_recurrence import validate_series_recurrence


RECURRENCE_FIELDS = frozenset({
    "recurrence_timezone", "dtstart_local_date", "dtstart_local_time",
    "recurrence_rule", "duration_minutes",
})
# Registrations a cancelled occurrence leaves people holding: anyone still expecting a
# place, a decision, or a promotion.
ACTIVE_REGISTRATION_STATUSES = (
    EventRegistration.Status.PENDING_APPROVAL,
    EventRegistration.Status.REGISTERED,
    EventRegistration.Status.WAITLISTED,
)


def recurrence_changed(series, changes):
    """Compare schedule VALUES, not which keys were sent.

    The staff console resubmits every field on each save, so key presence would treat a
    title-only edit of a published series as a schedule change and cancel every upcoming
    date. The candidate rule is normalised exactly as a save would normalise it.
    """
    if not set(changes) & RECURRENCE_FIELDS:
        return False
    candidate = EventSeries(**{field: getattr(series, field) for field in RECURRENCE_FIELDS})
    for field in RECURRENCE_FIELDS & set(changes):
        setattr(candidate, field, changes[field])
    candidate.recurrence_rule = validate_series_recurrence(candidate)
    return any(
        getattr(candidate, field) != getattr(series, field) for field in RECURRENCE_FIELDS
    )


def schedule_change_preview(series, *, effective_from=None, **changes):
    """Count what saving ``changes`` would cancel or remove; mutates nothing."""
    from apps.events.services_series import SERIES_FIELDS

    unknown = set(changes) - SERIES_FIELDS
    if unknown:
        raise serializers.ValidationError(
            {field: "This field cannot be updated." for field in sorted(unknown)}
        )
    if not recurrence_changed(series, changes):
        return {
            "recurrence_changed": False, "cancelled_occurrence_count": 0,
            "removed_draft_count": 0, "affected_registration_count": 0,
        }
    future = Event.objects.filter(
        series=series, starts_at__gte=effective_from or timezone.now(),
        status__in=(Event.Status.DRAFT, Event.Status.PUBLISHED),
    )
    published = future.filter(status=Event.Status.PUBLISHED)
    return {
        "recurrence_changed": True,
        "cancelled_occurrence_count": published.count(),
        "removed_draft_count": future.filter(status=Event.Status.DRAFT).count(),
        "affected_registration_count": EventRegistration.objects.filter(
            event__in=published, status__in=ACTIVE_REGISTRATION_STATUSES,
        ).count(),
    }

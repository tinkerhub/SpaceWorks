from django.db import transaction
from django.utils import timezone

from apps.events.exceptions import EventInvalidTransition
from apps.events.models import (
    Event,
    EventAttendanceCertificate,
    EventFeedbackSurvey,
)
from apps.events.service_payments import cancel_for_event
from apps.events.services_calendar import calendar_event_changed
from apps.events.services_certificates import revoke
from apps.makerspaces import limits
from apps.makerspaces.guards import require_module_locked


def _boundary():
    from apps.events import services

    return services


def _transition(event, actor, expected, new_status, action):
    services = _boundary()
    locked = services._locked_event(event.pk)
    if locked.status != expected:
        message = f"Cannot transition event from {locked.status} to {new_status}."
        raise EventInvalidTransition(message)
    locked.status = new_status
    locked.save(update_fields=["status", "updated_at"])
    calendar_event_changed(locked)
    meta = {"old_status": expected, "new_status": new_status}
    services._audit(locked, actor, action, locked, meta)
    services.notify_event_lifecycle(locked, new_status)
    return services._refresh(locked)


@transaction.atomic
def publish(event, *, actor):
    services = _boundary()
    locked = services._locked_event(event.pk)
    if locked.status != Event.Status.DRAFT:
        raise EventInvalidTransition("Only draft events can be published.")
    services._validate(locked)
    if locked.ends_at < timezone.now():
        raise EventInvalidTransition("Ended events cannot be published.")
    require_module_locked(locked.makerspace, "events")
    limits.check_quota(locked.makerspace, "events", adding=1)
    locked.status = Event.Status.PUBLISHED
    locked.save(update_fields=["status", "updated_at"])
    calendar_event_changed(locked)
    meta = {"old_status": Event.Status.DRAFT, "new_status": Event.Status.PUBLISHED}
    services._audit(locked, actor, "event.published", locked, meta)
    services.notify_event_lifecycle(locked, "published")
    return services._refresh(locked)


@transaction.atomic
def cancel(event, *, actor, notify=True):
    services = _boundary()
    locked = services._locked_event(event.pk)
    if locked.status != Event.Status.PUBLISHED:
        raise EventInvalidTransition(
            f"Cannot transition event from {locked.status} to {Event.Status.CANCELLED}."
        )
    survey = EventFeedbackSurvey.objects.select_for_update().filter(event=locked).first()
    # The event lock serializes certificate creation/activation. Let revoke take
    # registration then certificate locks, including unactivated render claims.
    certificates = list(EventAttendanceCertificate.objects.filter(
        registration__event=locked,
    ).exclude(status=EventAttendanceCertificate.Status.REVOKED).order_by("registration_id", "pk"))
    now = timezone.now()
    if survey is not None and survey.is_open:
        survey.is_open = False
        survey.closed_at = now
        survey.save(update_fields=["is_open", "closed_at", "updated_at"])
        services._audit(
            locked, actor, "event.feedback_survey_closed", survey,
            {"reason": "event_cancelled"},
        )
    for certificate in certificates:
        revoke(
            certificate, actor=actor,
            reason=EventAttendanceCertificate.RevocationReason.EVENT_CANCELLED,
        )
    locked.status = Event.Status.CANCELLED
    locked.save(update_fields=["status", "updated_at"])
    calendar_event_changed(locked, now=now)
    # A cancelled event must stop being payable: registrants' pending charges are
    # cancelled in this same transaction. Paid charges are left for staff to refund.
    cancelled_payment_ids, paid_count = cancel_for_event(locked, actor)
    services._audit(
        locked, actor, "event.cancelled", locked,
        {
            "old_status": Event.Status.PUBLISHED,
            "new_status": Event.Status.CANCELLED,
            "cancelled_payment_ids": cancelled_payment_ids,
            "paid_payment_count": paid_count,
        },
    )
    if notify:
        services.notify_event_lifecycle(locked, "cancelled")
    return services._refresh(locked)


@transaction.atomic
def complete(event, *, actor):
    return _transition(
        event, actor, Event.Status.PUBLISHED, Event.Status.COMPLETED, "event.completed"
    )

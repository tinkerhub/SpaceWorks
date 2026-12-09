from django.db import transaction
from django.utils import timezone

from apps.object_storage_lifecycle import storage_lifecycle

from apps.events.exceptions import EventInvalidTransition
from apps.events.models import (
    Event,
    EventAttendanceCertificate,
    EventFeedbackSurvey,
)
from apps.events.notifications_registrant import schedule_event_cancelled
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
    require_module_locked(locked.makerspace, "events", no_key=True)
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
    require_module_locked(locked.makerspace_id, "events", no_key=True)
    # A DRAFT may be cancelled too (it was never public, so nobody is notified). Series
    # callers only ever pass published dates, so their behaviour is unchanged.
    old_status = locked.status
    if old_status not in (Event.Status.DRAFT, Event.Status.PUBLISHED):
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
            {
                "reason": "event_cancelled",
                "before": {"is_open": True, "closed_at": None},
                "after": {"is_open": False, "closed_at": now.isoformat()},
            },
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
    # cancelled in this same transaction; paid ones are marked refund-owed for staff.
    cancelled_payment_ids, paid_count = cancel_for_event(locked, actor)
    services._audit(
        locked, actor, "event.cancelled", locked,
        {
            "old_status": old_status,
            "new_status": Event.Status.CANCELLED,
            "cancelled_payment_ids": cancelled_payment_ids,
            "paid_payment_count": paid_count,
        },
    )
    if notify and old_status == Event.Status.PUBLISHED:
        services.notify_event_lifecycle(locked, "cancelled")
    if old_status == Event.Status.PUBLISHED:
        # Every person holding or awaiting a place is emailed, independent of `notify`:
        # that flag only collapses the STAFF alert for a series into one message, and a
        # date nobody registered for emails nobody. After `cancel_for_event`, so a paid
        # place reads as refund-owed.
        schedule_event_cancelled(locked)
    return services._refresh(locked)


@transaction.atomic
def complete(event, *, actor):
    return _transition(
        event, actor, Event.Status.PUBLISHED, Event.Status.COMPLETED, "event.completed"
    )


def delete_draft(event, *, actor):
    """Delete a DRAFT nothing references: no registrations, no check-ins, not a series date.

    Anything that has been registered for (or paid for) must be cancelled instead, so its
    history and money trail survive. Series dates are owned by the series' schedule.
    """
    with storage_lifecycle(event.makerspace_id) as guard:
        guard.verify()
        with transaction.atomic():
            return _delete_draft(event, actor=actor, guard=guard)


def _delete_draft(event, *, actor, guard):
    from apps.events.models import EventCheckInEvent, EventRegistration
    from apps.inventory import public_image_storage

    services = _boundary()
    locked = services._locked_event(event.pk)
    require_module_locked(locked.makerspace, "events", no_key=True)
    if locked.status != Event.Status.DRAFT:
        raise EventInvalidTransition("Only draft events can be deleted; cancel it instead.")
    if locked.series_id is not None:
        raise EventInvalidTransition("Series dates are removed by editing the series.")
    if (
        EventRegistration.objects.filter(event=locked).exists()
        or EventCheckInEvent.objects.filter(event=locked).exists()
    ):
        raise EventInvalidTransition("This event has registrations; cancel it instead.")
    event_id, image_key = locked.pk, locked.image_key
    services._audit(
        locked, actor, "event.deleted", locked,
        {"event_id": event_id, "old_status": Event.Status.DRAFT},
    )
    guard.verify(locked.makerspace_id)
    makerspace = locked.makerspace
    locked.delete()
    if image_key:
        public_image_storage.release_public_image_on_commit(makerspace, image_key, guard=guard)
    return event_id

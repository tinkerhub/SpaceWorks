"""Email a registrant when STAFF cancel the place they hold.

Owner decision (2026-11): the registrant is emailed when staff cancel their registration
(`POST admin/event-registrations/<pk>/cancel/`) or cancel the whole event. A member who
cancels their own registration gets no email: they did it themselves and the page they
used already confirmed it.

This is a message to the person affected, not a staff alert, so it does not ride
`notify_lifecycle`. The Events row of the notification-channel matrix (off by default)
governs staff alerts and chat rooms, and the staff `registration_cancelled` / `cancelled`
alerts keep firing through it unchanged, so nothing here is sent twice. Everything in
`dispatch_email` still applies: the `email` module gate (a suppressed send is recorded as
a skipped EmailLog row), the makerspace SMTP or platform sender, the daily quota, and the
EmailLog row itself. Wording comes from the editable `events` member templates
(`registration_cancelled` and `cancelled`).

Sent after commit and fail-safe: a cancellation that rolls back sends nothing, and a
render or dispatch failure is logged per registrant without touching the committed
cancellation or the other registrants' emails.
"""

import logging

from django.db import transaction

from apps.events.models import EventRegistration
from apps.integrations.dispatch import dispatch_email
from apps.integrations.email_templates import render
from apps.integrations.email_templates_fablab import events_context
from apps.integrations.email_templates_registry_fablab_defaults import (
    EVENTS_REFUND_OWED_NOTE,
    EVENTS_REQUESTER_BODIES,
)
from apps.payments.models import Payment
from apps.payments.refunds import PAID_STATUSES

logger = logging.getLogger(__name__)

# Who still holds (or is queued for) a place when the whole event is cancelled.
LIVE_STATUSES = (
    EventRegistration.Status.PENDING_APPROVAL,
    EventRegistration.Status.REGISTERED,
    EventRegistration.Status.WAITLISTED,
)


def schedule_staff_cancelled_registration(registration_id):
    _on_commit([registration_id], "registration_cancelled")


def schedule_event_cancelled(event):
    """Snapshot the live registrants now, under the caller's event lock."""
    ids = list(
        EventRegistration.objects.filter(event=event, status__in=LIVE_STATUSES)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    if ids:
        _on_commit(ids, "cancelled")


def _on_commit(registration_ids, key):
    try:
        transaction.on_commit(lambda: _send(registration_ids, key), robust=True)
    except Exception:
        logger.warning(
            "event_registrant_email_schedule_failed",
            extra={"key": key, "registration_count": len(registration_ids)},
        )


def _refund_owed_ids(makerspace, registration_ids):
    return set(
        Payment.objects.filter(
            makerspace=makerspace,
            subject_type=Payment.SubjectType.EVENT_REGISTRATION,
            subject_id__in=registration_ids,
            status__in=PAID_STATUSES,
            refund_due_at__isnull=False,
            refunded_at__isnull=True,
        ).values_list("subject_id", flat=True)
    )


def _send(registration_ids, key):
    try:
        rows = list(
            EventRegistration.objects.filter(pk__in=registration_ids)
            .select_related("event__makerspace")
            .order_by("pk")
        )
        if not rows:
            return
        refund_owed = _refund_owed_ids(rows[0].event.makerspace, registration_ids)
    except Exception:
        logger.warning("event_registrant_email_load_failed", extra={"key": key})
        return
    for registration in rows:
        try:
            _send_one(registration, key, registration.pk in refund_owed)
        except Exception:
            logger.warning(
                "event_registrant_email_failed",
                extra={"key": key, "registration_id": registration.pk},
            )


def _send_one(registration, key, refund_owed):
    email = (registration.email or "").strip()
    if not email:
        return
    event = registration.event
    next_steps = EVENTS_REQUESTER_BODIES[key]
    if refund_owed:
        next_steps = f"{next_steps}\n\n{EVENTS_REFUND_OWED_NOTE}"
    context = events_context(event, key, registration, next_steps=next_steps)
    context["refund_owed"] = refund_owed
    rendered = render(event.makerspace, "events", "requester", key, context)
    dispatch_email(
        makerspace=event.makerspace,
        to_email=email,
        subject=rendered["subject"],
        text_body=rendered["text_body"],
        html_body=rendered["html_body"],
        stream="events",
        event=key,
        audience="requester",
    )

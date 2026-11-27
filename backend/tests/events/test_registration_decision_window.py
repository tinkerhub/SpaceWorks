"""The decision window the staff roster mirrors.

`EventRegistrationRoster` only offers Approve and Promote while the event is published and
has not ended, and keeps Reject available otherwise. These tests pin the backend rule that
UI gate copies, so the two cannot drift apart silently: if the service ever starts
accepting decisions on an ended or cancelled event, the roster's gate is wrong and must
move with it.
"""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.events import services
from apps.events.exceptions import EventInvalidTransition
from apps.events.models import Event, EventRegistration
from tests.events.test_admin_api import make_space
from tests.events.test_services import make_event, make_registration


pytestmark = pytest.mark.django_db


def _closed_events(slug):
    past_start = timezone.now() - timedelta(hours=3)
    return [
        make_event(
            make_space(f"{slug}-cancelled"),
            registration_requires_approval=True,
            status=Event.Status.CANCELLED,
        ),
        make_event(
            make_space(f"{slug}-completed"),
            registration_requires_approval=True,
            status=Event.Status.COMPLETED,
        ),
        make_event(
            make_space(f"{slug}-ended"),
            registration_requires_approval=True,
            starts_at=past_start,
            ends_at=past_start + timedelta(hours=1),
        ),
    ]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_approve_and_promote_refuse_outside_the_decision_window(index):
    event = _closed_events(f"decision-closed-{index}")[index]
    pending = make_registration(event, "pending@example.test", "pending_approval")
    waiting = make_registration(event, "waiting@example.test", "waitlisted")

    with pytest.raises(EventInvalidTransition):
        services.approve_registration(pending, actor=None)
    with pytest.raises(EventInvalidTransition):
        services.promote_registration(waiting, actor=None)

    pending.refresh_from_db()
    waiting.refresh_from_db()
    assert pending.status == EventRegistration.Status.PENDING_APPROVAL
    assert waiting.status == EventRegistration.Status.WAITLISTED
    assert not AuditLog.objects.filter(
        action__in=("event.registration_approved", "event.registration_promoted"),
    ).exists()


@pytest.mark.parametrize("index", [0, 1, 2])
def test_reject_stays_available_outside_the_decision_window(index):
    event = _closed_events(f"decision-reject-{index}")[index]
    pending = make_registration(event, "pending@example.test", "pending_approval")

    rejected = services.reject_registration(pending, actor=None)

    assert rejected.status == EventRegistration.Status.REJECTED
    assert AuditLog.objects.filter(
        action="event.registration_rejected", meta__registration_id=pending.pk,
    ).exists()


def test_approve_inside_the_window_confirms_a_place():
    event = make_event(
        make_space("decision-open"), registration_requires_approval=True, capacity=1,
    )
    pending = make_registration(event, "pending@example.test", "pending_approval")

    approved = services.approve_registration(pending, actor=None)

    assert approved.status == EventRegistration.Status.REGISTERED

"""Draft events can be cancelled, and deleted while nothing references them."""

import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.events import services
from apps.events.exceptions import EventInvalidTransition
from apps.events.models import Event, EventRegistration
from tests.events.collab_helpers import client_for, make_event, make_member, make_space, make_staff

# transaction=True: `delete_draft` takes `storage_lifecycle`, which refuses to start inside
# an already-open atomic block (the default django_db test transaction).
pytestmark = pytest.mark.django_db(transaction=True)


def cancel_url(event):
    return reverse("admin-event-cancel", kwargs={"pk": event.pk})


def detail_url(event):
    return reverse("admin-event-detail", kwargs={"pk": event.pk})


def test_staff_can_cancel_a_draft_without_notifying_anyone(monkeypatch):
    space = make_space("draft-cancel")
    staff = make_staff(space)
    draft = make_event(space, status=Event.Status.DRAFT)
    sent = []
    monkeypatch.setattr(services, "notify_event_lifecycle", lambda *args, **kw: sent.append(args))

    response = client_for(staff).post(cancel_url(draft), {}, format="json")

    assert response.status_code == 200 and response.data["status"] == "cancelled"
    entry = AuditLog.objects.get(action="event.cancelled")
    assert entry.meta["old_status"] == "draft" and entry.actor == staff
    assert sent == []


def test_staff_can_delete_an_unreferenced_draft_and_it_is_audited():
    space = make_space("draft-delete")
    staff = make_staff(space)
    draft = make_event(space, status=Event.Status.DRAFT)
    draft_id = draft.pk

    response = client_for(staff).delete(detail_url(draft))

    assert response.status_code == 204
    assert not Event.objects.filter(pk=draft_id).exists()
    entry = AuditLog.objects.get(action="event.deleted")
    assert entry.target_id == str(draft_id) or entry.target_id == draft_id
    assert entry.actor == staff and entry.makerspace == space


@pytest.mark.parametrize("status", [Event.Status.PUBLISHED, Event.Status.CANCELLED, Event.Status.COMPLETED])
def test_only_drafts_can_be_deleted(status):
    space = make_space(f"draft-only-{status}")
    staff = make_staff(space)
    event = make_event(space, status=status)
    assert client_for(staff).delete(detail_url(event)).status_code == 409
    assert Event.objects.filter(pk=event.pk).exists()
    assert not AuditLog.objects.filter(action="event.deleted").exists()


def test_a_draft_with_any_registration_must_be_cancelled_not_deleted():
    space = make_space("draft-referenced")
    draft = make_event(space, status=Event.Status.DRAFT)
    member = make_member(space)
    EventRegistration.objects.create(
        event=draft, member=member, name="m", email=member.email, phone="1",
        status=EventRegistration.Status.CANCELLED,
    )
    with pytest.raises(EventInvalidTransition):
        services.delete_draft(draft, actor=make_staff(space))
    assert Event.objects.filter(pk=draft.pk).exists()


def test_delete_and_draft_cancel_are_absent_with_events_off():
    space = make_space("draft-module-off")
    staff = make_staff(space)
    draft = make_event(space, status=Event.Status.DRAFT)
    space.enabled_modules = [key for key in space.enabled_modules if key != "events"]
    space.save(update_fields=["enabled_modules"])
    client = client_for(staff)
    assert client.delete(detail_url(draft)).status_code == 400
    assert client.post(cancel_url(draft), {}, format="json").status_code == 400
    draft.refresh_from_db()
    assert draft.status == Event.Status.DRAFT

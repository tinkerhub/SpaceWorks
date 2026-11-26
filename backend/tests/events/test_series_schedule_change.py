"""A series schedule change is detected by value, previewed, and announced."""

from datetime import time

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.events import services, services_series
from apps.events.models import Event, EventRegistration
from tests.events.test_event_series import client_for
from tests.events.test_series_inheritance_invariants import series_case
from tests.events.test_services import make_registration

pytestmark = pytest.mark.django_db


def schedule(series, **overrides):
    """Every recurrence field, as the staff console resubmits them on each save."""
    values = {
        "recurrence_timezone": series.recurrence_timezone,
        "dtstart_local_date": series.dtstart_local_date,
        "dtstart_local_time": series.dtstart_local_time,
        "recurrence_rule": series.recurrence_rule,
        "duration_minutes": series.duration_minutes,
    }
    values.update(overrides)
    return values


# Recurrence keys take the storage guard, which refuses an enclosing atomic block.
@pytest.mark.django_db(transaction=True)
def test_resubmitting_an_unchanged_schedule_keeps_every_date_and_registration():
    _space, actor, series, events = series_case("series-same-schedule")
    registration = make_registration(events[0], "keep@example.com")

    updated, created, removed = services_series.update_series(
        series, actor=actor, effective_from=timezone.now(), title="Renamed", **schedule(series),
    )

    assert (created, removed, updated.revision) == ([], [], series.revision)
    assert set(Event.objects.filter(series=series).values_list("status", flat=True)) == {"published"}
    assert Event.objects.get(pk=events[0].pk).title == "Renamed"
    registration.refresh_from_db()
    assert registration.status == EventRegistration.Status.REGISTERED
    assert not AuditLog.objects.filter(action="event.cancelled").exists()


# Recurrence keys take the storage guard, which refuses an enclosing atomic block.
@pytest.mark.django_db(transaction=True)
def test_unchanged_schedule_needs_no_effective_from():
    _space, actor, series, _events = series_case("series-same-no-cutoff")

    services_series.update_series(series, actor=actor, **schedule(series))

    assert not Event.objects.filter(series=series, status="cancelled").exists()


# Recurrence keys take the storage guard, which refuses an enclosing atomic block.
@pytest.mark.django_db(transaction=True)
def test_real_schedule_change_notifies_only_dates_people_hold(monkeypatch):
    _space, actor, series, events = series_case("series-moved")
    make_registration(events[1], "held@example.com")
    make_registration(events[2], "gone@example.com", EventRegistration.Status.CANCELLED)
    notified = []
    monkeypatch.setattr(
        services, "notify_event_lifecycle",
        lambda event, name, *args, **kwargs: notified.append((event.pk, name)),
    )

    services_series.update_series(
        series, actor=actor, effective_from=timezone.now(),
        **schedule(series, dtstart_local_time=time(11)),
    )

    assert set(Event.objects.filter(pk__in=[e.pk for e in events]).values_list("status", flat=True)) == {"cancelled"}
    assert notified == [(events[1].pk, "cancelled")]


def test_preview_counts_what_a_change_would_cancel_and_saves_nothing():
    space, actor, series, events = series_case("series-preview")
    make_registration(events[0], "one@example.com")
    make_registration(events[0], "two@example.com", EventRegistration.Status.WAITLISTED)
    make_registration(events[1], "old@example.com", EventRegistration.Status.CANCELLED)
    url = reverse("admin-event-series-detail", kwargs={"pk": series.pk}) + "?preview=true"
    payload = {
        **{key: str(value) for key, value in schedule(series).items()},
        "title": series.title,
        "effective_from": timezone.now().isoformat(),
    }

    unchanged = client_for(actor).patch(url, payload, format="json")
    changed = client_for(actor).patch(url, {**payload, "dtstart_local_time": "11:00:00"}, format="json")

    assert unchanged.status_code == 200
    assert unchanged.data["recurrence_changed"] is False
    assert changed.status_code == 200
    assert changed.data == {
        "recurrence_changed": True,
        "cancelled_occurrence_count": 3,
        "removed_draft_count": 0,
        "affected_registration_count": 2,
    }
    series.refresh_from_db()
    assert series.dtstart_local_time == time(10)
    assert set(Event.objects.filter(series=series).values_list("status", flat=True)) == {"published"}
    assert not AuditLog.objects.filter(makerspace=space, action="event.series_updated").exists()

"""`can_complete` mirrors `complete_series` exactly, so the console never offers a 409."""

import pytest

from apps.events import services_recurrence, services_series_lifecycle
from apps.events.exceptions import EventInvalidTransition
from apps.events.models import Event, EventSeries
from apps.events.serializers_series import EventSeriesDetailSerializer
from tests.events.test_event_series import create_daily_series, make_manager, make_space

pytestmark = pytest.mark.django_db


def can_complete(series):
    series.refresh_from_db()
    return EventSeriesDetailSerializer(series).data["can_complete"]


def exhausted(monkeypatch, value):
    monkeypatch.setattr(services_recurrence, "recurrence_exhausted", lambda *a, **k: value)
    monkeypatch.setattr(services_series_lifecycle, "recurrence_exhausted", lambda *a, **k: value)


def test_flag_tracks_every_backend_precondition(monkeypatch):
    space = make_space("series-can-complete")
    actor = make_manager(space)
    series, _created = create_daily_series(space, actor)
    exhausted(monkeypatch, True)
    assert can_complete(series) is False  # still a draft series

    EventSeries.objects.filter(pk=series.pk).update(status=EventSeries.Status.PUBLISHED)
    series.occurrences.update(status=Event.Status.PUBLISHED)
    assert can_complete(series) is False  # dates still open
    with pytest.raises(EventInvalidTransition):
        services_series_lifecycle.complete_series(series, actor=actor)

    series.occurrences.update(status=Event.Status.COMPLETED)
    exhausted(monkeypatch, False)
    assert can_complete(series) is False  # schedule unbounded / not exhausted

    exhausted(monkeypatch, True)
    assert can_complete(series) is True
    completed = services_series_lifecycle.complete_series(series, actor=actor)
    assert completed.status == EventSeries.Status.COMPLETED

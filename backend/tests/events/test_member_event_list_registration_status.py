"""The member event list says which events the caller is already registered for.

Without it the list kept offering "Register" for an event the member had already joined,
and pressing it only produced a duplicate-registration error.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.events.models import EventRegistration
from tests.events.collab_helpers import (
    client_for,
    collaborate,
    make_event,
    make_member,
    make_space,
)

pytestmark = pytest.mark.django_db


def list_url(space):
    return reverse("member-collaborative-events", kwargs={"makerspace_id": space.pk})


def register_url(space, event):
    return reverse(
        "member-collaborative-event-register",
        kwargs={"makerspace_id": space.pk, "pk": event.pk},
    )


def statuses(member, space):
    response = client_for(member).get(list_url(space))
    assert response.status_code == 200
    return {row["id"]: row["my_registration_status"] for row in response.data}


def test_a_registered_event_reports_its_status_and_others_report_none():
    host, partner = make_space("host"), make_space("partner")
    joined = make_event(host, title="Joined")
    other = make_event(host, title="Other")
    collaborate(joined, partner)
    collaborate(other, partner)
    member = make_member(partner, "visitor")
    assert client_for(member).post(register_url(partner, joined), {}, format="json").status_code == 201

    assert statuses(member, partner) == {
        joined.pk: EventRegistration.Status.REGISTERED,
        other.pk: None,
    }


def test_another_members_registration_does_not_show():
    host = make_space("host")
    event = make_event(host)
    first, second = make_member(host, "first"), make_member(host, "second")
    assert client_for(first).post(register_url(host, event), {}, format="json").status_code == 201

    assert statuses(second, host) == {event.pk: None}


def test_a_cancelled_registration_lets_the_member_register_again():
    host = make_space("host")
    event = make_event(host)
    member = make_member(host, "visitor")
    assert client_for(member).post(register_url(host, event), {}, format="json").status_code == 201
    EventRegistration.objects.filter(event=event, member=member).update(
        status=EventRegistration.Status.CANCELLED,
    )

    assert statuses(member, host) == {event.pk: None}


def test_a_rejected_registration_remains_visible_to_its_owner():
    host = make_space("host")
    event = make_event(host)
    member = make_member(host, "visitor")
    assert client_for(member).post(register_url(host, event), {}, format="json").status_code == 201
    EventRegistration.objects.filter(event=event, member=member).update(
        status=EventRegistration.Status.REJECTED,
    )

    assert statuses(member, host) == {event.pk: EventRegistration.Status.REJECTED}


def test_the_status_costs_one_query_for_the_whole_list():
    host = make_space("host")
    events = [make_event(host, title=f"Event {n}") for n in range(3)]
    member = make_member(host, "visitor")
    client = client_for(member)
    client.get(list_url(host))  # warm per-process caches

    with CaptureQueriesContext(connection) as few:
        client.get(list_url(host))
    for event in events[1:]:
        assert client.post(register_url(host, event), {}, format="json").status_code == 201
    more = [make_event(host, title=f"More {n}") for n in range(3)]
    with CaptureQueriesContext(connection) as many:
        response = client.get(list_url(host))

    assert len(response.data) == len(events) + len(more)
    assert len(many.captured_queries) == len(few.captured_queries)

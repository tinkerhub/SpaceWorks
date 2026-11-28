"""Account history never adopts a request filed under another identity.

On `anyone` the request belongs to the shared anonymous principal and on `checked_in`
to the roster person's walk-in principal -- even when the visitor was signed in. A
matching contact email or a live session must not pull either into "My requests":
history is ownership, never a free-text match (CLAUDE.md, public request submission).
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from apps.checkin.client import CheckinEntry
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.request_access import MODE_ANYONE, MODE_CHECKED_IN
from tests.own_requests.own_requests_support import (
    hardware, history_lab, history_url, providers,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


def _submit(lab, body, key, client=None):
    return (client or APIClient()).post(
        reverse("hardware_requests:request-submit", args=[lab.space.slug]),
        {**body, "requested_for": "Bench", "items": [{"product_id": lab.product.id, "quantity": 1}]},
        format="json", HTTP_IDEMPOTENCY_KEY=key,
    )


def test_account_less_request_with_the_accounts_email_is_not_its_history(history_lab):
    lab = history_lab
    lab.space.public_request_mode = MODE_ANYONE
    lab.space.save(update_fields=["public_request_mode"])
    owned = hardware(lab)

    response = _submit(
        lab, {"contact_name": "Same Person", "contact_email": lab.user.email.upper()}, "anon-1",
    )
    assert response.status_code == 201, response.content

    history = lab.client.get(history_url(lab))
    assert history.status_code == 200, history.data
    assert [str(row["public_token"]) for row in history.data["results"]] == [str(owned.public_token)]


def test_checkin_request_made_while_signed_in_is_not_the_accounts_history(history_lab):
    lab = history_lab
    lab.space.public_request_mode = MODE_CHECKED_IN
    lab.space.checkin_space_id = 1
    lab.space.save(update_fields=["public_request_mode", "checkin_space_id"])
    now = datetime.now(timezone.utc)
    entry = CheckinEntry(
        mid=91, name="Roster Person", avatar="", purpose="Working on a project",
        project_name="Rover", check_in_time=now - timedelta(hours=1),
        check_out_time=None, space_id=1,
    )

    with patch("apps.checkin.client.fetch_roster", return_value=[entry]):
        response = _submit(lab, {"checkin_mid": 91, "name": "Roster Person"}, "ci-1", lab.client)
    assert response.status_code == 201, response.content
    filed = HardwareRequest.objects.get(public_token=response.json()["public_token"])
    assert filed.requester != lab.user and filed.requester.is_walk_in

    history = lab.client.get(history_url(lab))
    assert history.status_code == 200, history.data
    assert history.data["count"] == 0

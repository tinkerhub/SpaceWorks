"""Grouped hardware history preserves the ownership and pagination contracts."""

from urllib.parse import urlsplit

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.hardware_requests.models import HardwareRequest
from tests.accounts.test_restricted_return_only_session import _login, _member, _set_status
from tests.own_requests.own_requests_support import (
    ITEM_KEYS, hardware, history_lab, history_url, providers,
)

pytestmark = pytest.mark.django_db


def test_recent_history_groups_owned_requests_with_full_counts(history_lab):
    lab = history_lab
    status = HardwareRequest.Status
    pending = [hardware(lab, status=status.PENDING_APPROVAL) for _ in range(4)]
    returned = [hardware(lab, status=status.RETURNED) for _ in range(5)]
    HardwareRequest.objects.filter(pk__in=[row.pk for row in pending + returned]).update(
        created_at=timezone.now(),
    )
    hardware(lab, owner=lab.other)
    hardware(lab, space=lab.other_space, status=status.RETURNED)
    hardware(lab, status=status.DRAFT)

    response = lab.client.get(history_url(lab), {"view": "recent"})

    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "private, no-store"
    body = response.json()
    assert set(body) == {"groups"}
    assert [group["status"] for group in body["groups"]] == [status.PENDING_APPROVAL, status.RETURNED]
    for group, rows in zip(body["groups"], (pending, returned), strict=True):
        assert set(group) == {"status", "count", "results"}
        assert group["count"] == len(rows)
        assert [row["public_token"] for row in group["results"]] == [
            str(row.public_token) for row in reversed(rows[-3:])
        ]
        for result in group["results"]:
            assert set(result) == {"public_token", "status", "created_at", "items"}
            assert result["status"] == group["status"]
            assert set(result["items"][0]) == ITEM_KEYS


@pytest.mark.parametrize("query", ["view=unknown", "view=", "view=recent&view=recent"])
def test_invalid_recent_view_returns_a_field_error(history_lab, query):
    response = history_lab.client.get(f"{history_url(history_lab)}?{query}")
    assert response.status_code == 400, response.content
    assert set(response.json()) == {"view"}
    assert response.json()["view"]


def test_default_history_still_paginates_all_statuses(history_lab):
    lab = history_lab
    rows = [hardware(lab) for _ in range(24)]
    rows.append(hardware(lab, status=HardwareRequest.Status.DRAFT))
    HardwareRequest.objects.filter(pk__in=[row.pk for row in rows]).update(created_at=timezone.now())

    first = lab.client.get(history_url(lab))
    assert first.status_code == 200, first.content
    page = first.json()
    assert set(page) == {"count", "next", "previous", "results"}
    assert page["count"] == 25 and page["previous"] is None
    assert [row["public_token"] for row in page["results"]] == [
        str(row.public_token) for row in reversed(rows[1:])
    ]
    assert page["results"][0]["status"] == HardwareRequest.Status.DRAFT

    next_url = urlsplit(page["next"])
    second = lab.client.get(f"{next_url.path}?{next_url.query}")
    assert second.status_code == 200, second.content
    page = second.json()
    assert page["count"] == 25 and page["next"] is None and page["previous"]
    assert [row["public_token"] for row in page["results"]] == [str(rows[0].public_token)]


def test_recent_history_requires_authentication(history_lab):
    response = APIClient().get(history_url(history_lab), {"view": "recent"})
    assert response.status_code == 401, response.content


def test_return_only_session_can_read_recent_history(history_lab):
    space, member = _member("restricted-recent-history")
    loan = hardware(history_lab, owner=member, space=space, status=HardwareRequest.Status.ISSUED)
    hardware(history_lab, space=space, status=HardwareRequest.Status.ISSUED)
    _set_status(member, User.AccessStatus.RESTRICTED)

    client, login = _login(member)
    assert login.status_code == 200, login.content
    assert login.json()["user"]["return_only"] is True
    response = client.get(history_url(history_lab, space=space), {"view": "recent"})

    assert response.status_code == 200, response.content
    group, = response.json()["groups"]
    assert group["status"] == HardwareRequest.Status.ISSUED and group["count"] == 1
    assert [row["public_token"] for row in group["results"]] == [str(loan.public_token)]

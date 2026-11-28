"""The per-person (mid) budget is charged only once the roster has matched the name.

Every mid is readable from the public roster. A bucket charged before the name match
would let anyone who read a person's mid exhaust that person's budget from rotating
IPs, locking them out of borrowing. The IP budget is what still stands in front of the
upstream call, and it must trip before the roster is fetched.
"""

from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.checkin.throttles import CheckinMidThrottle
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.hardware_requests.throttles import AnonymousRequestIpBurstThrottle
from tests.checkin.test_self_checkout_views import (
    _entry,
    _evidence,
    _identity_payload,
    _space as _self_checkout_space,
    _stub_storage,
    _tool,
)
from tests.checkin.test_submit_flow import _product, _space, _submit

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def small_mid_budget(monkeypatch):
    monkeypatch.setattr(
        CheckinMidThrottle,
        "THROTTLE_RATES",
        {**CheckinMidThrottle.THROTTLE_RATES, "checkin_mid": "2/hour"},
    )


def _ip_client(index):
    return APIClient(REMOTE_ADDR=f"10.77.0.{index}")


def test_wrong_names_from_rotating_ips_do_not_spend_the_persons_budget(small_mid_budget):
    space = _space("mid-after-verify-submit")
    product = _product(space)

    with patch("apps.checkin.client.fetch_roster", return_value=[_entry()]):
        attacks = [
            _submit(space, product, mid=443, name="Mallory Guess",
                    key=f"attack-{index}", client=_ip_client(index))
            for index in range(1, 6)
        ]
        real = [
            _submit(space, product, mid=443, name="Ada Example",
                    key=f"real-{index}", client=_ip_client(100 + index))
            for index in range(1, 4)
        ]

    # Five failed matches (more than the whole 2/hour budget) cost Ada nothing...
    assert [response.status_code for response in attacks] == [403] * 5
    assert {response.json()["code"] for response in attacks} == {"not_checked_in"}
    # ...and her own verified submissions are still budgeted: two pass, the third is 429.
    assert [response.status_code for response in real] == [201, 201, 429]
    assert HardwareRequest.objects.filter(makerspace=space).count() == 2


def test_the_ip_budget_trips_before_the_roster_is_fetched(monkeypatch):
    monkeypatch.setattr(
        AnonymousRequestIpBurstThrottle,
        "THROTTLE_RATES",
        {**AnonymousRequestIpBurstThrottle.THROTTLE_RATES, "anonymous_request_ip_burst": "2/hour"},
    )
    space = _space("mid-after-verify-ip")
    product = _product(space)
    client = _ip_client(9)

    with patch("apps.checkin.client.fetch_roster", return_value=[_entry()]) as roster:
        responses = [
            _submit(space, product, mid=443, name="Mallory Guess",
                    key=f"flood-{index}", client=client)
            for index in range(3)
        ]

    assert [response.status_code for response in responses] == [403, 403, 429]
    assert roster.call_count == 2


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_wrong_names_on_self_checkout_do_not_lock_the_person_out(monkeypatch, small_mid_budget):
    space = _self_checkout_space("mid-after-verify-checkout")
    _, qr = _tool(space)
    monkeypatch.setattr(
        "apps.checkin.client.fetch_roster", lambda makerspace=None, *, cached: [_entry()]
    )
    _stub_storage(monkeypatch)
    url = reverse("hardware_requests:public-tool-checkout", args=[space.slug])

    attacks = [
        _ip_client(index).post(
            url,
            _identity_payload(443, "Mallory Guess", payload=qr.payload, evidence_id=1),
            format="json",
        )
        for index in range(1, 6)
    ]
    assert [response.status_code for response in attacks] == [403] * 5

    client = _ip_client(200)
    upload = _evidence(client, space, 443, "Ada Example", EvidencePhoto.EvidenceType.ISSUE)
    assert upload.status_code == 201, upload.content
    checkout = client.post(
        url,
        _identity_payload(
            443, "Ada Example", payload=qr.payload, evidence_id=upload.data["evidence_id"]
        ),
        format="json",
    )

    assert checkout.status_code == 201, checkout.content
    assert PublicToolLoan.objects.filter(makerspace=space).count() == 1

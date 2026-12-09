from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.checkin.identity import resolve_principal
from apps.checkin.models import CheckinIdentity
from apps.checkin.throttles import CheckinHistoryMidThrottle, CheckinLookupIpBurstThrottle, CheckinMidThrottle
from apps.checkin.verification import roster_binding
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from apps.makerspaces.models import Makerspace
from apps.makerspaces.request_access import MODE_ANYONE
from tests.checkin.roster_fakes import PUBLIC_IP, FakeResponse, fake_dns, fake_upstream
from tests.checkin.test_submit_flow import _entry, _product, _space, _submit
from tests.own_requests.own_requests_support import ITEM_KEYS

GROUP_KEYS = {"status", "results"}
RESULT_KEYS = {"status", "created_at", "items"}
ROSTER_URL = "https://roster.example.net/active"
IDENTITY = {"checkin_mid": 443, "name": "Ada Example"}


@pytest.fixture
def space(settings):
    settings.CHECKIN_API_URL = ROSTER_URL
    settings.CHECKIN_REQUIRED_PURPOSE = "Working on a project"
    settings.API_CLIENT_AUTH_REQUIRED = False
    return _space("checkin-history")


@pytest.fixture
def roster():
    with patch("apps.checkin.client.fetch_roster", return_value=[_entry()]) as fetch:
        yield fetch


def _history(space, payload=IDENTITY, *, client=None):
    return (client or APIClient()).post(
        reverse("checkin:history", args=[space.slug]), payload, format="json",
    )


def _request(space, identity, **overrides):
    provenance = {"checkin_identity": identity, "checkin_roster_binding": roster_binding(space)}
    return HardwareRequest.objects.create(
        makerspace=space, requester=identity.user, requester_username=identity.user.username,
        checkin_verified_at=timezone.now(), **(provenance | overrides),
    )


@pytest.fixture
def recorded_request(space):
    return _request(space, resolve_principal(space, _entry()))


def _groups(response):
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "private, no-store"
    body = response.json()
    assert set(body) == {"groups"}
    return body["groups"]


@pytest.mark.django_db
class TestCheckinHistory:
    @pytest.mark.parametrize(("changes", "status", "field", "value"), [
        ({"public_request_mode": MODE_ANYONE}, 404, "code", "not_found"),
        ({"enabled_modules": ["public_inventory"]}, 400, "module",
         "request_workflow is disabled for this makerspace."),
    ])
    def test_policy_and_module_guards_precede_roster(self, space, roster, changes, status, field, value):
        Makerspace.objects.filter(pk=space.pk).update(**changes)
        response = _history(space, {})
        assert response.status_code == status, response.content
        assert response.json()[field] == value
        roster.assert_not_called()

    @pytest.mark.parametrize("payload", [{}, {"checkin_mid": "invalid", "name": " "}])
    def test_malformed_input_returns_field_errors(self, space, roster, payload):
        response = _history(space, payload)
        assert response.status_code == 400, response.content
        assert set(response.json()) == {"checkin_mid", "name"}
        roster.assert_not_called()

    def test_name_must_match_the_selected_mid(self, space, roster):
        roster.return_value.append(_entry(mid=444, name="Bea Example"))
        response = _history(space, {"checkin_mid": 443, "name": "Bea Example"})
        assert response.status_code == 403, response.content
        assert response.json()["code"] == "not_checked_in"
        roster.assert_called_once_with(space, cached=False)

    def test_upstream_http_failure_is_a_503_with_reason(self, space, monkeypatch):
        Makerspace.objects.filter(pk=space.pk).update(checkin_api_url=ROSTER_URL)
        fake_dns(monkeypatch, {"roster.example.net": [PUBLIC_IP]})
        calls = fake_upstream(monkeypatch, {"roster.example.net": FakeResponse(status=502)})
        response = _history(space)
        assert response.status_code == 503, response.content
        assert response.json()["code"] == "checkin_unavailable"
        assert response.json()["reason"] == "unavailable"
        assert calls == [("roster.example.net", PUBLIC_IP, "/active")]

    def test_only_verified_matches_spend_the_history_budget(self, monkeypatch, space, roster):
        for throttle in (CheckinHistoryMidThrottle, CheckinMidThrottle, CheckinLookupIpBurstThrottle):
            monkeypatch.setattr(throttle, "THROTTLE_RATES", {**throttle.THROTTLE_RATES, throttle.scope: "1/hour"})
        client = APIClient(REMOTE_ADDR="10.78.0.1")
        for index in (2, 3):
            attacker = APIClient(REMOTE_ADDR=f"10.78.0.{index}")
            assert _history(space, IDENTITY | {"name": "Different Person"}, client=attacker).status_code == 403
        assert _groups(_history(space, client=client)) == []
        exhausted = _history(space, client=APIClient(REMOTE_ADDR="10.78.0.4"))
        assert exhausted.status_code == 429, exhausted.content
        assert roster.call_count == 4
        lookup = client.post(reverse("checkin:lookup", args=[space.slug]), {"name": IDENTITY["name"]}, format="json")
        assert lookup.status_code == 200, lookup.content
        assert [match["mid"] for match in lookup.json()] == [IDENTITY["checkin_mid"]]
        submitted = _submit(space, _product(space), mid=443, name=IDENTITY["name"], client=client)
        assert submitted.status_code == 201, submitted.content

    def test_first_read_does_not_mint_a_principal(self, space, roster):
        before = (User.objects.count(), CheckinIdentity.objects.count())
        assert _groups(_history(space)) == []
        assert (User.objects.count(), CheckinIdentity.objects.count()) == before

    def test_history_locks_space_before_existing_principal(self, space, roster, recorded_request):
        with CaptureQueriesContext(connection) as queries:
            groups = _groups(_history(space))

        assert [group["status"] for group in groups] == [recorded_request.status]
        # A verified identity refresh takes these same row locks in this order.
        locked_tables = [
            query["sql"].partition(' FROM "')[2].partition('"')[0]
            for query in queries.captured_queries
            if "FOR NO KEY UPDATE" in query["sql"]
        ]
        assert locked_tables == [Makerspace._meta.db_table, User._meta.db_table]

    @pytest.mark.parametrize("access_status", [User.AccessStatus.RESTRICTED, User.AccessStatus.SUSPENDED])
    def test_existing_identity_access_and_metadata(self, space, roster, recorded_request, access_status):
        identity = recorded_request.checkin_identity
        User.objects.filter(pk=identity.user_id).update(access_status=access_status)
        roster.return_value = [_entry(name="Renamed Person")]
        last_seen = identity.last_seen_at
        groups = _groups(_history(space, IDENTITY | {"name": "Renamed Person"}))
        expected = [recorded_request.status] if access_status == User.AccessStatus.RESTRICTED else []
        assert [group["status"] for group in groups] == expected
        identity.refresh_from_db()
        assert identity.last_seen_at == last_seen
        assert identity.user.display_name == IDENTITY["name"]

    def test_history_requires_its_own_tenant_and_checkin_provenance(self, space, roster, recorded_request):
        identity = recorded_request.checkin_identity
        _request(space, identity, checkin_identity=None, status=HardwareRequest.Status.REJECTED)
        _request(_space("foreign-history"), identity, status=HardwareRequest.Status.RETURNED)
        _request(space, identity, checkin_roster_binding="", status=HardwareRequest.Status.CANCELLED)
        group, = _groups(_history(space))
        assert group["status"] == recorded_request.status

    def test_history_rechecks_current_purpose_after_fetch(self, space, roster, recorded_request):
        def fetch(verified_space, *, cached):
            assert verified_space.pk == space.pk and cached is False
            Makerspace.objects.filter(pk=space.pk).update(checkin_required_purpose="Attending orientation")
            return [_entry()]

        roster.side_effect = fetch
        response = _history(space)

        assert response.status_code == 403, response.content
        assert response.json()["code"] == "project_required"
        roster.assert_called_once_with(space, cached=False)

    def test_space_id_change_hides_previous_history(self, space, roster, recorded_request):
        Makerspace.objects.filter(pk=space.pk).update(checkin_space_id=2)
        roster.return_value = [_entry(space_id=2)]
        assert _groups(_history(space)) == []

    def test_deployment_roster_change_hides_history_from_colliding_mid(self, space, roster, recorded_request):
        roster.return_value = [_entry(name="New Roster Person")]
        with override_settings(CHECKIN_API_URL="https://new-roster.example.net/active"):
            assert _groups(_history(space, IDENTITY | {"name": "New Roster Person"})) == []

    def test_newest_three_per_status_with_only_allowlisted_fields(self, space, roster):
        status = HardwareRequest.Status
        identity = resolve_principal(space, _entry())
        product = _product(space)
        now = timezone.now()
        for stage in (status.ACCEPTED, status.PENDING_APPROVAL, status.DRAFT):
            for quantity, age in enumerate((1, 2, 0, 0), start=1):
                request = _request(space, identity, status=stage, requested_for="Private purpose")
                HardwareRequest.objects.filter(pk=request.pk).update(created_at=now - timedelta(days=age))
                HardwareRequestItem.objects.create(request=request, product=product, requested_quantity=quantity)

        groups = _groups(_history(space))
        assert [group["status"] for group in groups] == [status.PENDING_APPROVAL, status.ACCEPTED]
        for group in groups:
            assert set(group) == GROUP_KEYS
            assert [result["items"][0]["requested_quantity"] for result in group["results"]] == [4, 3, 1]
            for result in group["results"]:
                assert set(result) == RESULT_KEYS
                assert set(result["items"][0]) == ITEM_KEYS

def test_history_openapi_documents_errors_and_exact_public_fields():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    operation = schema["paths"]["/api/v1/public/{makerspace_slug}/checkin/history"]["post"]

    def properties(ref):
        return schema["components"]["schemas"][ref["$ref"].rsplit("/", 1)[1]]["properties"]

    def response_properties(status):
        return properties(operation["responses"][status]["content"]["application/json"]["schema"])

    assert "code" in response_properties("423")
    assert set(response_properties("503")) == {"detail", "code", "reason"}
    body = response_properties("200")
    assert set(body) == {"groups"}
    group = properties(body["groups"]["items"])
    assert set(group) == GROUP_KEYS
    result = properties(group["results"]["items"])
    assert set(result) == RESULT_KEYS
    assert set(properties(result["items"]["items"])) == ITEM_KEYS


@pytest.mark.django_db
def test_claim_bearer_is_refused_before_history_verification(settings, space, roster):
    from tests.accounts.claim_helpers_p7 import redeemed_claim

    settings.MEMBER_CLAIM_SESSION_TTL_SECONDS = 600
    harness = redeemed_claim("checkin-history-claim")
    assert harness.claim_client.get("/api/v1/auth/me").status_code == 200

    response = _history(space, client=harness.claim_client)

    assert response.status_code == 403
    roster.assert_not_called()

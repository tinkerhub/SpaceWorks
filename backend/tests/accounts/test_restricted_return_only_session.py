"""A RESTRICTED member signs in to a return-only session (owner decision, 2026-11).

The session may read the auth payload, read its own requests, keep presence, upload return
evidence, return its OWN self-checkout loan and sign out. Everything else answers 403 with
the restriction error. Suspended accounts and restricted staff keep the old refusal. These
tests use real password logins and bearer tokens -- `force_authenticate` would skip the
authentication class that enforces the gate.
"""

import uuid

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import rbac
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.evidence.models import EvidencePhoto
from apps.evidence.storage import EvidenceValidationResult
from apps.hardware_requests.models import PublicToolLoan
from apps.makerspaces.models import MakerspaceMembership
from apps.presence.models import PresenceSession
from apps.separability import registry
from tests.test_public_self_checkout import (
    checkout_payload,
    checkout_url,
    eligible_member,
    evidence_url,
    make_product,
    make_qr,
    make_space,
    return_payload,
    return_url,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("_storage"),
    pytest.mark.filterwarnings("ignore::UserWarning"),
]
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
ME = "/api/v1/auth/me"
ORIGIN = "http://localhost:5000"
PASSWORD = "pw-strong-123"


@pytest.fixture
def _storage(monkeypatch, settings):
    cache.clear()
    settings.CORS_ALLOWED_ORIGINS = [ORIGIN]
    settings.API_CLIENT_AUTH_REQUIRED = False
    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.presigned_upload",
        lambda object_key, content_type: {"url": "https://storage.test/u", "fields": {}},
    )
    monkeypatch.setattr(
        "apps.evidence.storage.finalize_upload",
        lambda evidence, max_bytes: EvidenceValidationResult(size=123, content_type="image/png"),
    )


def _member(slug):
    space = make_space(slug)
    user = eligible_member(space, f"{slug}-member")
    user.set_password(PASSWORD)
    user.save(update_fields=["password"])
    return space, user


def _set_status(user, status):
    User.objects.filter(pk=user.pk).update(access_status=status)


def _login(user):
    client = APIClient(REMOTE_ADDR="10.30.40.50")
    response = client.post(LOGIN, {"username": user.username, "password": PASSWORD}, format="json")
    if response.status_code == 200:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    return client, response


def _restricted_loan(slug):
    """A member borrows while ACTIVE, then is restricted while still signed in."""
    space, user = _member(slug)
    qr = make_qr(space, make_product(space, public_self_checkout_enabled=True))
    client, _ = _login(user)
    checkout = client.post(checkout_url(space), checkout_payload(space, user, qr.payload), format="json")
    assert checkout.status_code == 201, checkout.data
    _set_status(user, User.AccessStatus.RESTRICTED)
    return space, user, qr, client


def _refused(response):
    assert response.status_code == 403, response.content
    assert response.json() == {"detail": "Account access is restricted.", "code": "account_restricted"}


# ------------------------------------------------------------------------- sign-in


def test_restricted_member_signs_in_to_a_return_only_session():
    space, user = _member("ro-login")
    _set_status(user, User.AccessStatus.RESTRICTED)

    client, response = _login(user)

    assert response.status_code == 200, response.data
    assert response.data["surface"] == "member"
    assert response.data["user"]["access_status"] == "restricted"
    assert response.data["user"]["return_only"] is True
    me = client.get(ME)
    assert me.status_code == 200
    assert me.data["return_only"] is True
    refreshed = client.post(REFRESH, HTTP_X_REFRESH_CSRF="1", HTTP_ORIGIN=ORIGIN)
    assert refreshed.status_code == 200, refreshed.content
    assert "access" in refreshed.data


def test_active_member_payload_says_so():
    _, user = _member("ro-active")
    _, response = _login(user)
    assert response.data["user"]["access_status"] == "active"
    assert response.data["user"]["return_only"] is False


def test_suspended_member_still_cannot_sign_in_or_refresh():
    _, user = _member("ro-suspended")
    client, _ = _login(user)
    _set_status(user, User.AccessStatus.SUSPENDED)

    _, denied = _login(user)
    refreshed = client.post(REFRESH, HTTP_X_REFRESH_CSRF="1", HTTP_ORIGIN=ORIGIN)

    assert denied.status_code == 401
    assert "user" not in denied.data
    assert refreshed.status_code == 403


def test_restricted_staff_keep_the_old_refusal():
    space, user = _member("ro-staff")
    MakerspaceMembership.objects.filter(user=user, makerspace=space).update(
        role=MakerspaceMembership.Role.SPACE_MANAGER, assigned_role=None
    )
    client, issued = _login(user)
    assert issued.status_code == 200
    _set_status(user, User.AccessStatus.RESTRICTED)

    _, denied = _login(user)
    refreshed = client.post(REFRESH, HTTP_X_REFRESH_CSRF="1", HTTP_ORIGIN=ORIGIN)

    assert denied.status_code == 401
    assert refreshed.status_code == 403
    _refused(client.get(f"/api/v1/admin/makerspace/{space.pk}/pending-requests"))


# ----------------------------------------------------------------- what it may do


def test_restricted_member_reads_own_requests_and_returns_own_loan_with_evidence():
    space, user, qr, client = _restricted_loan("ro-return")

    history = client.get(f"/api/v1/public/{space.slug}/requests/mine")
    assert history.status_code == 200, history.content
    assert [row["status"] for row in history.data["results"]] == ["issued"]

    upload = client.post(
        evidence_url(space),
        {"evidence_type": EvidencePhoto.EvidenceType.RETURN, "content_type": "image/png"},
        format="json",
    )
    assert upload.status_code == 201, upload.content
    returned = client.post(
        return_url(space),
        return_payload(space, user, qr.payload, evidence_id=upload.data["evidence_id"]),
        format="json",
    )

    assert returned.status_code == 200, returned.content
    loan = PublicToolLoan.objects.get(makerspace=space)
    assert loan.status == PublicToolLoan.Status.RETURNED
    assert loan.return_evidence_id == upload.data["evidence_id"]
    assert AuditLog.objects.filter(action="public_tool.returned", actor=user).count() == 1
    assert client.post("/api/v1/auth/logout", HTTP_ORIGIN=ORIGIN, HTTP_X_REFRESH_CSRF="1").status_code == 200


def test_restricted_member_keeps_presence_and_reads_public_pages_anonymously():
    space, user = _member("ro-presence")
    client, _ = _login(user)
    _set_status(user, User.AccessStatus.RESTRICTED)

    assert client.get(f"/api/v1/public/{space.slug}/presence-sessions/current").status_code == 200
    assert client.post(f"/api/v1/public/{space.slug}/presence-sessions/current/end").status_code == 200
    started = client.post(
        f"/api/v1/public/{space.slug}/presence-sessions", {"duration_minutes": 60}, format="json"
    )
    assert started.status_code == 201, started.content
    assert client.get(f"/api/v1/public/{space.slug}/inventory/").status_code == 200


def test_return_access_reports_own_loan_when_presence_is_tombstoned(monkeypatch):
    space, user, _, client = _restricted_loan("ro-return-access")
    other = eligible_member(space, "ro-return-access-other")
    other.set_password(PASSWORD)
    other.save(update_fields=["password"])
    other_client, _ = _login(other)
    path = f"/api/v1/public/{space.slug}/tools/return-access"
    PresenceSession.objects.filter(member=user, makerspace=space).update(ended_at=timezone.now())
    assert client.get(path).data == {"active": False, "can_return_tools": True}

    monkeypatch.setitem(registry._runtime_apps._entries, "presence", False)
    response = client.get(path)
    assert response.status_code == 200
    assert response.data == {"active": True, "can_return_tools": True}
    assert response.headers["Cache-Control"] == "private, no-store"
    assert other_client.get(path).data == {"active": True, "can_return_tools": False}
    assert APIClient().get(path).status_code == 401


# --------------------------------------------------------------- what it may not


def test_restricted_member_is_refused_everything_else():
    space, user, qr, client = _restricted_loan("ro-refused")

    _refused(client.post(checkout_url(space), checkout_payload(space, user, qr.payload), format="json"))
    _refused(client.post(f"/api/v1/public/{space.slug}/requests", {}, format="json"))
    _refused(client.post(
        f"/api/v1/public/{space.slug}/events/{uuid.uuid4()}/register/", {}, format="json"
    ))
    _refused(client.get("/api/v1/memberships/me"))
    _refused(client.get(f"/api/v1/member/makerspaces/{space.pk}/profile"))
    _refused(client.get(f"/api/v1/public/{space.slug}/machine-service-requests/mine"))
    _refused(client.post("/api/v1/auth/change-password", {}, format="json"))
    _refused(client.get(f"/api/v1/admin/makerspace/{space.pk}/pending-requests"))
    # The issue photo is the first step of borrowing: still refused by the view.
    issue = client.post(
        evidence_url(space),
        {"evidence_type": EvidencePhoto.EvidenceType.ISSUE, "content_type": "image/png"},
        format="json",
    )
    assert issue.status_code == 403
    assert PublicToolLoan.objects.filter(makerspace=space).count() == 1


def test_restriction_narrows_and_restore_widens_a_live_session():
    _, user = _member("ro-live")
    client, _ = _login(user)
    assert client.get("/api/v1/memberships/me").status_code == 200

    _set_status(user, User.AccessStatus.RESTRICTED)
    _refused(client.get("/api/v1/memberships/me"))

    _set_status(user, User.AccessStatus.ACTIVE)
    assert client.get("/api/v1/memberships/me").status_code == 200


def test_suspension_refuses_an_existing_browser_token_even_on_return_only_routes():
    space, user = _member("ro-suspended-live")
    client, _ = _login(user)
    _set_status(user, User.AccessStatus.SUSPENDED)

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post(f"/api/v1/public/{space.slug}/presence-sessions").status_code == 401


def test_suspension_also_refuses_direct_rbac_checks_for_preexisting_staff_authority():
    from tests.return_helpers import make_member

    space = make_space("ro-suspended-rbac")
    user = make_member("ro-suspended-rbac-manager", space)
    assert rbac.can(user, rbac.Action.MANAGE_MAKERSPACE, space.pk)
    _set_status(user, User.AccessStatus.SUSPENDED)
    user.refresh_from_db()
    assert not rbac.can(user, rbac.Action.MANAGE_MAKERSPACE, space.pk)


def test_social_web_member_session_admits_restricted_but_not_device_or_staff():
    from apps.accounts.services_social_identity import SocialResolutionError
    from apps.accounts.services_social_login import assert_social_user_active

    _, user = _member("ro-social")
    _set_status(user, User.AccessStatus.RESTRICTED)
    user.refresh_from_db()

    assert_social_user_active(user, return_only_ok=True)
    with pytest.raises(SocialResolutionError):
        assert_social_user_active(user)
    _set_status(user, User.AccessStatus.SUSPENDED)
    user.refresh_from_db()
    with pytest.raises(SocialResolutionError):
        assert_social_user_active(user, return_only_ok=True)


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_return_still_requires_ownership():
    space, _, qr, _ = _restricted_loan("ro-other")
    other_space_user = eligible_member(space, "ro-other-2")
    other_space_user.set_password(PASSWORD)
    other_space_user.save(update_fields=["password"])
    _set_status(other_space_user, User.AccessStatus.RESTRICTED)
    client, _ = _login(other_space_user)

    response = client.post(return_url(space), return_payload(space, other_space_user, qr.payload), format="json")

    assert response.status_code == 403
    assert response.json()["code"] == "requester_blocked"


def test_every_allowlisted_route_name_still_exists():
    """A renamed URL would silently drop out of the allowlist and strand the return flow."""
    from django.urls import get_resolver

    from apps.accounts.restricted_session import ANONYMOUS_ROUTES, RETURN_ONLY_ROUTES

    names = set()

    def walk(patterns, prefix=""):
        for pattern in patterns:
            if hasattr(pattern, "url_patterns"):
                namespace = getattr(pattern, "namespace", None)
                walk(pattern.url_patterns, f"{prefix}{namespace}:" if namespace else prefix)
            elif pattern.name:
                names.add(f"{prefix}{pattern.name}")

    walk(get_resolver().url_patterns)
    assert {name for name, _ in RETURN_ONLY_ROUTES | ANONYMOUS_ROUTES} <= names

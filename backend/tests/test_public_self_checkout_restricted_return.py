"""A RESTRICTED borrower may give a self-checked-out tool back, and nothing more.

Restriction exists to stop new borrowing. Refusing the return as well only keeps the
hardware out longer, so the return path (and its return-evidence upload) admits a
restricted member or check-in person for their OWN loan, with the same evidence,
remark, ownership and audit rules as anyone else. Checkout stays refused, and a
suspended account stays refused everywhere.
"""

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.checkin.identity import resolve_principal
from apps.evidence.models import EvidencePhoto
from apps.evidence.storage import EvidenceValidationResult
from apps.hardware_requests.models import PublicToolLoan
from tests.checkin.test_self_checkout_views import (
    _entry,
    _evidence,
    _identity_payload,
    _space as _checkin_space,
    _stub_storage,
    _tool,
)
from tests.test_public_self_checkout import (
    checkout_payload,
    checkout_url,
    eligible_member,
    evidence_url,
    make_product,
    make_qr,
    make_space,
    member_client,
    return_payload,
    return_url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("_storage")]


@pytest.fixture
def _storage(monkeypatch):
    # Throttle counters live in the shared cache; clear them so IP budgets do not leak in.
    cache.clear()
    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.presigned_upload",
        lambda object_key, content_type: {"url": "https://storage.test/u", "fields": {}},
    )
    monkeypatch.setattr(
        "apps.evidence.storage.finalize_upload",
        lambda evidence, max_bytes: EvidenceValidationResult(size=123, content_type="image/png"),
    )


def _set_status(user, status):
    User.objects.filter(pk=user.pk).update(access_status=status)
    user.refresh_from_db()


def _member_loan(slug):
    space = make_space(slug)
    user = eligible_member(space, f"{slug}-member")
    qr = make_qr(space, make_product(space, public_self_checkout_enabled=True))
    client = member_client(user)
    checkout = client.post(
        checkout_url(space), checkout_payload(space, user, qr.payload), format="json"
    )
    assert checkout.status_code == 201, checkout.data
    return space, user, qr, client


# ------------------------------------------------------------------------ members


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_member_can_return_their_own_loan():
    space, user, qr, client = _member_loan("restricted-member-return")
    _set_status(user, User.AccessStatus.RESTRICTED)

    upload = client.post(
        evidence_url(space),
        {"evidence_type": EvidencePhoto.EvidenceType.RETURN, "content_type": "image/png"},
        format="json",
    )
    assert upload.status_code == 201, upload.data
    response = client.post(
        return_url(space),
        return_payload(space, user, qr.payload, evidence_id=upload.data["evidence_id"]),
        format="json",
    )

    assert response.status_code == 200, response.data
    loan = PublicToolLoan.objects.get(makerspace=space)
    assert loan.status == PublicToolLoan.Status.RETURNED
    assert loan.return_evidence_id == upload.data["evidence_id"]
    assert AuditLog.objects.filter(action="public_tool.returned", actor=user).count() == 1


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_member_return_still_requires_a_remark():
    space, user, qr, client = _member_loan("restricted-member-remark")
    _set_status(user, User.AccessStatus.RESTRICTED)

    response = client.post(
        return_url(space), return_payload(space, user, qr.payload, remark=""), format="json"
    )

    assert response.status_code == 400
    assert PublicToolLoan.objects.get(makerspace=space).status == PublicToolLoan.Status.CHECKED_OUT


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_member_still_cannot_check_out():
    space = make_space("restricted-member-checkout")
    user = eligible_member(space, "restricted-member-checkout-member")
    qr = make_qr(space, make_product(space, public_self_checkout_enabled=True))
    _set_status(user, User.AccessStatus.RESTRICTED)
    client = member_client(user)

    issue_upload = client.post(
        evidence_url(space),
        {"evidence_type": EvidencePhoto.EvidenceType.ISSUE, "content_type": "image/png"},
        format="json",
    )
    checkout = client.post(
        checkout_url(space), checkout_payload(space, user, qr.payload), format="json"
    )

    assert issue_upload.status_code == 403
    assert checkout.status_code == 403
    assert checkout.data["code"] == "membership_required"
    assert not PublicToolLoan.objects.exists()


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_member_cannot_return_someone_elses_loan():
    space, _, qr, _ = _member_loan("restricted-member-other")
    other = eligible_member(space, "restricted-member-other-2")
    _set_status(other, User.AccessStatus.RESTRICTED)

    response = member_client(other).post(
        return_url(space), return_payload(space, other, qr.payload), format="json"
    )

    assert response.status_code == 403
    assert response.data["code"] == "requester_blocked"
    assert PublicToolLoan.objects.get(makerspace=space).status == PublicToolLoan.Status.CHECKED_OUT


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_suspended_member_still_cannot_return():
    space, user, qr, client = _member_loan("suspended-member-return")
    _set_status(user, User.AccessStatus.SUSPENDED)

    response = client.post(
        return_url(space), return_payload(space, user, qr.payload), format="json"
    )

    assert response.status_code == 403
    assert PublicToolLoan.objects.get(makerspace=space).status == PublicToolLoan.Status.CHECKED_OUT


# ------------------------------------------------------------------- check-in people


def _roster(monkeypatch):
    monkeypatch.setattr(
        "apps.checkin.client.fetch_roster",
        lambda makerspace=None, *, cached: [_entry(), _entry(mid=884, name="Bee Sample")],
    )


def _checkin_loan(monkeypatch, slug):
    space = _checkin_space(slug)
    _, qr = _tool(space)
    _roster(monkeypatch)
    _stub_storage(monkeypatch)
    client = APIClient(REMOTE_ADDR="10.20.30.50")
    upload = _evidence(client, space, 443, "Ada Example", EvidencePhoto.EvidenceType.ISSUE)
    checkout = client.post(
        reverse("hardware_requests:public-tool-checkout", args=[space.slug]),
        _identity_payload(443, "Ada Example", payload=qr.payload,
                          evidence_id=upload.data["evidence_id"]),
        format="json",
    )
    assert checkout.status_code == 201, checkout.content
    return space, qr, client


def _checkin_return(client, space, mid, name, qr):
    upload = _evidence(client, space, mid, name, EvidencePhoto.EvidenceType.RETURN)
    if upload.status_code != 201:
        return upload
    return client.post(
        reverse("hardware_requests:public-tool-return", args=[space.slug]),
        _identity_payload(mid, name, payload=qr.payload,
                          evidence_id=upload.data["evidence_id"], remark="Back on the shelf."),
        format="json",
    )


def _restrict_checkin_person(space, status, **entry):
    identity = resolve_principal(space, _entry(**entry))
    _set_status(identity.user, status)
    return identity


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_checkin_person_can_return_their_own_tool(monkeypatch):
    space, qr, client = _checkin_loan(monkeypatch, "restricted-checkin-return")
    identity = _restrict_checkin_person(space, User.AccessStatus.RESTRICTED)

    response = _checkin_return(client, space, 443, "Ada Example", qr)

    assert response.status_code == 200, response.content
    loan = PublicToolLoan.objects.get(makerspace=space)
    assert loan.status == PublicToolLoan.Status.RETURNED
    assert loan.return_evidence.uploaded_by_id == identity.user_id
    assert AuditLog.objects.filter(
        action="public_tool.returned", actor_id=identity.user_id
    ).count() == 1


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_checkin_person_still_cannot_check_out(monkeypatch):
    space = _checkin_space("restricted-checkin-checkout")
    _, qr = _tool(space)
    _roster(monkeypatch)
    _stub_storage(monkeypatch)
    identity = _restrict_checkin_person(space, User.AccessStatus.RESTRICTED)
    client = APIClient(REMOTE_ADDR="10.20.30.51")
    evidence = EvidencePhoto.objects.create(
        makerspace=space, evidence_type=EvidencePhoto.EvidenceType.ISSUE,
        object_key=f"evidence/{space.id}/issue/restricted", uploaded_by=identity.user,
    )

    upload = _evidence(client, space, 443, "Ada Example", EvidencePhoto.EvidenceType.ISSUE)
    checkout = client.post(
        reverse("hardware_requests:public-tool-checkout", args=[space.slug]),
        _identity_payload(443, "Ada Example", payload=qr.payload, evidence_id=evidence.pk),
        format="json",
    )

    assert upload.status_code == 403
    assert checkout.status_code == 403
    assert checkout.json()["code"] == "checkin_access_restricted"
    assert not PublicToolLoan.objects.exists()


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restricted_checkin_person_cannot_return_someone_elses_tool(monkeypatch):
    space, qr, client = _checkin_loan(monkeypatch, "restricted-checkin-other")
    _restrict_checkin_person(space, User.AccessStatus.RESTRICTED, mid=884, name="Bee Sample")

    response = _checkin_return(client, space, 884, "Bee Sample", qr)

    assert response.status_code == 403
    assert response.data["code"] == "requester_blocked"
    assert PublicToolLoan.objects.get(makerspace=space).status == PublicToolLoan.Status.CHECKED_OUT


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_suspended_checkin_person_still_cannot_return(monkeypatch):
    space, qr, client = _checkin_loan(monkeypatch, "suspended-checkin-return")
    _restrict_checkin_person(space, User.AccessStatus.SUSPENDED)

    response = _checkin_return(client, space, 443, "Ada Example", qr)

    assert response.status_code == 403
    assert response.json()["code"] == "checkin_access_restricted"
    assert PublicToolLoan.objects.get(makerspace=space).status == PublicToolLoan.Status.CHECKED_OUT

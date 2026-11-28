"""Self-checkout CHECKOUT re-checks the borrower's current standing (owner decision).

Restricting or suspending a member takes effect at their next checkout, not at their next
sign-in: the view guard reads the account row on every request, and the workflow repeats
the check on a locked row inside the checkout transaction. Returns stay open to a
RESTRICTED borrower (see `test_public_self_checkout_restricted_return.py`).
"""

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.accounts.models import User
from apps.evidence.models import EvidencePhoto
from apps.evidence.storage import EvidenceValidationResult
from apps.hardware_requests import self_checkout_workflow
from apps.hardware_requests.models import PublicToolLoan
from apps.hardware_requests.workflow_errors import RequesterBlocked
from apps.presence import guard
from tests.test_public_self_checkout import (
    checkout_payload,
    checkout_url,
    eligible_member,
    make_product,
    make_qr,
    make_space,
    member_client,
    public_evidence,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("_storage")]


@pytest.fixture
def _storage(monkeypatch):
    cache.clear()
    monkeypatch.setattr(
        "apps.evidence.storage.finalize_upload",
        lambda evidence, max_bytes: EvidenceValidationResult(size=123, content_type="image/png"),
    )


def _setup(slug):
    space = make_space(slug)
    user = eligible_member(space, f"{slug}-member")
    qr = make_qr(space, make_product(space, public_self_checkout_enabled=True))
    return space, user, qr


def _checkout(space, user, qr):
    evidence = public_evidence(space, user, EvidencePhoto.EvidenceType.ISSUE)
    return self_checkout_workflow.checkout_tool(space, user, qr.payload, evidence_id=evidence.pk)


@pytest.mark.parametrize("status", [User.AccessStatus.RESTRICTED, User.AccessStatus.SUSPENDED])
def test_workflow_refuses_a_borrower_who_lost_standing(status):
    space, user, qr = _setup(f"recheck-{status}")
    User.objects.filter(pk=user.pk).update(access_status=status)

    # `user` is the stale in-memory copy a long-lived session would carry.
    assert user.access_status == User.AccessStatus.ACTIVE
    with pytest.raises(RequesterBlocked):
        _checkout(space, user, qr)
    assert not PublicToolLoan.objects.exists()


def test_workflow_admits_an_active_borrower():
    space, user, qr = _setup("recheck-active")
    loan = _checkout(space, user, qr)
    assert loan.status == PublicToolLoan.Status.CHECKED_OUT


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_restriction_landing_after_the_view_guard_still_refuses_the_checkout(monkeypatch):
    """The locked re-check closes the gap between the view guard and the loan write."""
    space, user, qr = _setup("recheck-race")
    original = guard.require_active_member_presence

    def restrict_after_guard(actor, makerspace, **kwargs):
        result = original(actor, makerspace, **kwargs)
        User.objects.filter(pk=actor.pk).update(access_status=User.AccessStatus.RESTRICTED)
        return result

    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.require_active_member_presence",
        restrict_after_guard,
    )

    response = member_client(user).post(
        checkout_url(space), checkout_payload(space, user, qr.payload), format="json"
    )

    assert response.status_code == 403
    assert response.json()["code"] == "requester_blocked"
    assert not PublicToolLoan.objects.exists()


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_suspended_member_with_a_live_session_is_refused_at_checkout():
    space, user, qr = _setup("recheck-suspended-live")
    client = member_client(user)
    User.objects.filter(pk=user.pk).update(access_status=User.AccessStatus.SUSPENDED)

    response = client.post(
        checkout_url(space), checkout_payload(space, user, qr.payload), format="json"
    )

    assert response.status_code == 403
    assert not PublicToolLoan.objects.exists()

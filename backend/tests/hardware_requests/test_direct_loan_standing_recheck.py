"""Desk handout re-checks the borrower's standing on a locked row inside its transaction.

The view and the workflow's pre-check read the borrower before any lock is taken, so a
restriction that commits between that read and the loan write used to slip through. The
locked re-check (`self_checkout_standing.require_borrowing_standing`) closes the gap and
answers with the pre-check's own error, so the desk sees one refusal either way.
"""

import pytest
from django.test import override_settings

from apps.accounts.models import User
from apps.hardware_requests import direct_loan_workflow
from apps.hardware_requests.models import PublicToolLoan
from apps.presence.guard import MemberPresenceRequired
from tests.test_admin_direct_loans import (
    _direct_issue_evidence,
    authed,
    direct_url,
    eligible_member,
    make_admin,
    make_product,
    make_space,
)
from tests.test_direct_loan_membership_off import _allow_upload

pytestmark = pytest.mark.django_db


def _issue(space, admin, borrower, product):
    return authed(admin).post(
        direct_url(space),
        {
            "borrower_id": borrower.id,
            "evidence_id": _direct_issue_evidence(space).id,
            "items": [{"product_id": product.id, "quantity": 1}],
        },
        format="json",
    )


def _restrict_after_first_check(monkeypatch, status):
    """Let the unlocked pre-check pass, then restrict the borrower before the lock."""
    original = direct_loan_workflow.require_eligible_borrower
    calls = []

    def restrict_after_pre_check(borrower, makerspace):
        result = original(borrower, makerspace)
        if not calls:
            User.objects.filter(pk=borrower.pk).update(access_status=status)
        calls.append(borrower.pk)
        return result

    monkeypatch.setattr(
        direct_loan_workflow, "require_eligible_borrower", restrict_after_pre_check
    )
    return calls


def _issue_direct(space, admin, borrower, product):
    return direct_loan_workflow.issue_direct_loan(
        space,
        admin,
        borrower=borrower,
        evidence_id=_direct_issue_evidence(space).id,
        remark="",
        qr_payloads=[],
        items=[{"product_id": product.id, "quantity": 1}],
    )


@pytest.mark.parametrize("status", [User.AccessStatus.RESTRICTED, User.AccessStatus.SUSPENDED])
def test_stale_borrower_copy_is_refused_with_the_pre_check_error(monkeypatch, status):
    _allow_upload(monkeypatch)
    space = make_space(f"handout-stale-{status}")
    admin = make_admin(space)
    product = make_product(space)
    borrower = eligible_member(space, "stale-borrower")
    User.objects.filter(pk=borrower.pk).update(access_status=status)

    # The unlocked pre-check refuses a borrower it can SEE is restricted ...
    with pytest.raises(MemberPresenceRequired):
        _issue_direct(space, admin, User.objects.get(pk=borrower.pk), product)
    # ... and the locked re-check refuses the stale ACTIVE copy the view resolved
    # before the restriction landed, with that same error.
    assert borrower.access_status == User.AccessStatus.ACTIVE
    with pytest.raises(MemberPresenceRequired):
        _issue_direct(space, admin, borrower, product)
    assert not PublicToolLoan.objects.exists()


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
@pytest.mark.parametrize("status", [User.AccessStatus.RESTRICTED, User.AccessStatus.SUSPENDED])
def test_restriction_landing_after_the_pre_check_refuses_the_handout(monkeypatch, status):
    _allow_upload(monkeypatch)
    space = make_space(f"handout-recheck-{status}")
    admin = make_admin(space)
    product = make_product(space)
    borrower = eligible_member(space, "restricted-mid-issue")
    calls = _restrict_after_first_check(monkeypatch, status)

    response = _issue(space, admin, borrower, product)

    assert calls == [borrower.pk]  # the pre-check ran and passed; the locked row refused
    assert response.status_code == 403, response.data
    assert response.data["code"] == "membership_required"
    assert not PublicToolLoan.objects.exists()
    product.refresh_from_db()
    assert product.available_quantity == product.total_quantity


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_active_borrower_handout_is_unchanged(monkeypatch):
    _allow_upload(monkeypatch)
    space = make_space("handout-recheck-active")
    admin = make_admin(space)
    borrower = eligible_member(space, "still-active")

    response = _issue(space, admin, borrower, make_product(space))

    assert response.status_code == 201, response.data
    loan = PublicToolLoan.objects.get()
    assert loan.requester == borrower
    assert loan.status == PublicToolLoan.Status.CHECKED_OUT

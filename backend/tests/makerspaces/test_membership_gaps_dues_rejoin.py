"""2026-11 membership gaps: dues on reactivation, staff-revoked rejoin, invitation consent.

1. A reactivated member owes fresh dues; the earlier period's charge stays as history.
2. A member staff revoked cannot rejoin an OPEN space instantly -- it becomes a request.
3. An invitation is approvable only once its invitee accepted it (staff roles included).
4. A person with an unaccepted invitation is told to accept it rather than join around it.
"""

import pytest
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.audit import services as audit
from apps.makerspaces import membership_services
from apps.makerspaces.membership_activation import _activate_membership
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MembershipRequest
from apps.payments.models import Payment
from tests.makerspaces.test_membership_j2 import client_for, manager, membership, role, space, user
from tests.payments.test_domain_charges import enable_payments

pytestmark = pytest.mark.django_db


def _paid_space(slug, monkeypatch):
    makerspace = space(slug)
    makerspace.membership_dues_amount = "20.00"
    makerspace.save(update_fields=["membership_dues_amount", "updated_at"])
    enable_payments(makerspace, "membership")
    monkeypatch.setattr("apps.makerspaces.membership_payments.create_checkout", lambda _payment: None)
    return makerspace


def _dues(member_row):
    return Payment.objects.filter(
        subject_type=Payment.SubjectType.MAKERSPACE_MEMBERSHIP, subject_id=member_row.pk,
    ).order_by("created_at", "pk")


# --- 1. dues on reactivation --------------------------------------------------


def test_reactivation_raises_a_fresh_charge_at_the_current_price_and_keeps_history(monkeypatch):
    makerspace = _paid_space("dues-react", monkeypatch)
    actor = manager(makerspace, "dues-react-manager")
    person = user("dues-react-member")
    member_role = role(makerspace, "member")

    first = _activate_membership(actor, makerspace, person, member_role, source="open")
    membership_services.revoke_membership(actor, first, "left the lab")
    assert [p.status for p in _dues(first)] == [Payment.Status.CANCELED]

    makerspace.membership_dues_amount = "25.00"
    makerspace.save(update_fields=["membership_dues_amount", "updated_at"])
    _activate_membership(actor, makerspace, person, member_role, source="approval")

    charges = list(_dues(first))
    assert [p.status for p in charges] == [Payment.Status.CANCELED, Payment.Status.PENDING]
    assert str(charges[1].amount) == "25.00"
    assert str(charges[0].amount) == "20.00"


def test_reactivation_after_a_paid_period_still_raises_new_dues(monkeypatch):
    makerspace = _paid_space("dues-paid", monkeypatch)
    actor = manager(makerspace, "dues-paid-manager")
    person = user("dues-paid-member")
    member_role = role(makerspace, "member")
    first = _activate_membership(actor, makerspace, person, member_role, source="open")
    Payment.objects.filter(pk=_dues(first).get().pk).update(status=Payment.Status.PAID_OFFLINE)

    membership_services.revoke_membership(actor, first)
    _activate_membership(actor, makerspace, person, member_role, source="approval")

    assert [p.status for p in _dues(first)] == [Payment.Status.PAID_OFFLINE, Payment.Status.PENDING]


def test_a_still_open_charge_is_reused_never_duplicated(monkeypatch):
    makerspace = _paid_space("dues-open", monkeypatch)
    actor = manager(makerspace, "dues-open-manager")
    person = user("dues-open-member")
    member_role = role(makerspace, "member")
    first = _activate_membership(actor, makerspace, person, member_role, source="open")
    # A revoke whose best-effort cancel did not land leaves the charge pending.
    MakerspaceMembership.objects.filter(pk=first.pk).update(status="revoked")

    _activate_membership(actor, makerspace, person, member_role, source="approval")

    assert _dues(first).count() == 1


def test_the_database_allows_only_one_open_dues_charge_per_membership(monkeypatch):
    from django.db import IntegrityError, transaction

    makerspace = _paid_space("dues-db", monkeypatch)
    actor = manager(makerspace, "dues-db-manager")
    first = _activate_membership(actor, makerspace, user("dues-db-member"), role(makerspace, "member"), source="open")
    pending = _dues(first).get()
    # bulk_create skips Payment.save()'s own constraint validation, so this proves the
    # database index itself refuses a second open charge.
    with pytest.raises(IntegrityError), transaction.atomic():
        Payment.objects.bulk_create([Payment(
            makerspace=makerspace, subject_type=pending.subject_type, subject_id=pending.subject_id,
            member=pending.member, amount="1.00", currency=pending.currency, created_by=actor,
        )])


# --- 2. staff-revoked rejoin ---------------------------------------------------


def test_staff_revoked_member_cannot_rejoin_an_open_space_instantly():
    makerspace = space("rejoin-open", membership_policy=Makerspace.MembershipPolicy.OPEN)
    actor = manager(makerspace, "rejoin-manager")
    person = user("rejoin-member")
    row = membership(person, makerspace, status="active")
    membership_services.revoke_membership(actor, row, "conduct")

    response = client_for(person).post(f"/api/v1/public/{makerspace.slug}/membership-requests", {}, format="json")

    assert response.status_code == 201
    assert response.data["outcome"] == "requested"
    row.refresh_from_db()
    assert row.status == "revoked"
    request = MembershipRequest.objects.get(makerspace=makerspace, user=person, state="requested")
    entry = AuditLog.objects.get(action="membership.requested", target_id=str(request.pk))
    assert entry.meta["rejoin_after_revocation"] is True

    approved = membership_services.approve_request(actor, request, role(makerspace, "member"))
    assert approved.status == "active"


def test_a_never_revoked_person_still_joins_an_open_space_instantly():
    makerspace = space("rejoin-fresh", membership_policy=Makerspace.MembershipPolicy.OPEN)
    outcome = membership_services.request_membership(user("rejoin-fresh-member"), makerspace)
    assert outcome["outcome"] == "joined"


def test_a_peer_referral_does_not_undo_a_staff_revocation():
    makerspace = space("rejoin-referral", referrals_enabled=True)
    actor = manager(makerspace, "rejoin-referral-manager")
    referrer = user("rejoin-referrer")
    membership(referrer, makerspace, status="active", can_refer=True)
    person = user("rejoin-referred")
    row = membership(person, makerspace, status="active")
    membership_services.revoke_membership(actor, row)

    referral = membership_services.refer_membership(referrer, makerspace, person.email)
    response = client_for(person).get("/api/v1/memberships/invitations")
    assert response.status_code == 200
    invitation = response.data["invitations"][0]
    assert invitation["id"] == referral.pk
    assert invitation["auto_activates"] is True
    assert invitation["can_claim"] is True
    assert invitation["activates_on_claim"] is False
    claimed = membership_services.claim_invitation(person, referral.pk)

    assert isinstance(claimed, MembershipRequest)
    assert claimed.state == MembershipRequest.State.INVITED
    row.refresh_from_db()
    assert row.status == "revoked"


# --- 3. invitations need the invitee's acceptance ------------------------------


@pytest.mark.parametrize("role_slug", ["member", "inventory_manager"])
def test_an_unaccepted_invitation_cannot_be_approved_staff_roles_included(role_slug):
    makerspace = space(f"consent-{role_slug.replace('_', '-')}")
    actor = manager(makerspace, f"consent-{role_slug}-manager")
    invitee = user(f"consent-{role_slug}-invitee")
    invitation = membership_services.invite_membership(actor, makerspace, invitee.email, role(makerspace, role_slug))
    assert invitation.user_id == invitee.pk  # bound by address, NOT accepted

    with pytest.raises(ValidationError) as refused:
        membership_services.approve_request(actor, invitation, role(makerspace, role_slug))
    assert "Waiting for the invitee to accept" in str(refused.value.detail)
    assert not MakerspaceMembership.objects.filter(makerspace=makerspace, user=invitee, status="active").exists()

    membership_services.claim_invitation(invitee, invitation.pk)
    assert membership_services.approve_request(actor, invitation, role(makerspace, role_slug)).status == "active"


def test_the_admin_queue_reports_acceptance_and_refuses_an_early_approve():
    makerspace = space("consent-api")
    actor = manager(makerspace, "consent-api-manager")
    invitee = user("consent-api-invitee")
    invitation = membership_services.invite_membership(actor, makerspace, invitee.email, role(makerspace, "member"))
    client = client_for(actor)

    row = client.get("/api/v1/admin/membership-requests", {"makerspace_id": makerspace.id}).data["results"][0]
    assert (row["claimed"], row["approvable"]) == (False, False)
    early = client.post(f"/api/v1/admin/membership-requests/{invitation.pk}/approve",
                        {"role_id": role(makerspace, "member").id}, format="json")
    assert early.status_code == 400

    membership_services.claim_invitation(invitee, invitation.pk)
    row = client.get("/api/v1/admin/membership-requests", {"makerspace_id": makerspace.id}).data["results"][0]
    assert (row["claimed"], row["approvable"]) == (True, True)


def test_an_invitation_claimed_before_the_marker_existed_stays_approvable():
    makerspace = space("consent-legacy")
    actor = manager(makerspace, "consent-legacy-manager")
    invitee = user("consent-legacy-invitee")
    invitation = membership_services.invite_membership(actor, makerspace, invitee.email, role(makerspace, "member"))
    # Pre-marker claim: only the append-only audit entry records the acceptance.
    audit.record(invitee, "membership.invitation_claimed", makerspace=makerspace, target=invitation)

    assert membership_services.approve_request(actor, invitation, role(makerspace, "member")).status == "active"


def test_join_requests_are_unaffected_by_the_acceptance_rule():
    makerspace = space("consent-join", membership_policy=Makerspace.MembershipPolicy.REQUEST)
    actor = manager(makerspace, "consent-join-manager")
    outcome = membership_services.request_membership(user("consent-join-person"), makerspace)
    request = MembershipRequest.objects.get(pk=outcome["request_id"])
    assert membership_services.approve_request(actor, request, role(makerspace, "member")).status == "active"


# --- 4. join while invited ----------------------------------------------------


@pytest.mark.parametrize("policy", ["open", "request"])
def test_join_is_refused_while_an_unaccepted_invitation_waits(policy):
    makerspace = space(f"invited-join-{policy}", membership_policy=policy)
    actor = manager(makerspace, f"invited-join-{policy}-manager")
    invitee = user(f"invited-join-{policy}-person")
    membership_services.invite_membership(actor, makerspace, invitee.email, role(makerspace, "inventory_manager"))

    response = client_for(invitee).post(f"/api/v1/public/{makerspace.slug}/membership-requests", {}, format="json")

    assert response.status_code == 400
    assert "Accept the invitation instead" in str(response.data)
    assert not MakerspaceMembership.objects.filter(makerspace=makerspace, user=invitee).exists()

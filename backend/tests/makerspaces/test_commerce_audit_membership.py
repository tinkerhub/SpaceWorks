from unittest.mock import patch

import pytest
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.makerspaces import membership_services
from apps.makerspaces.membership_activation import _activate_membership
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MembershipRequest
from apps.payments.models import Payment
from apps.payments.recovery import CHARGE_FAILED
from apps.payments.recovery_retry import retry_followup
from tests.makerspaces.test_membership_gaps_dues_rejoin import _dues, _paid_space
from tests.makerspaces.test_membership_j2 import manager, membership, role, space, user


pytestmark = pytest.mark.django_db


def test_peer_claim_rechecks_a_revocation_between_lookup_and_activation(monkeypatch):
    makerspace = space("referral-revoke-race", referrals_enabled=True)
    staff = manager(makerspace, "referral-race-manager")
    referrer = user("referral-race-referrer")
    membership(referrer, makerspace, status="active", can_refer=True)
    # This invitation was issued before the account existed and is deliberately left open.
    invitee_name = "referral-race-invitee"
    referral = membership_services.refer_membership(referrer, makerspace, f"{invitee_name}@example.test")
    invitee = user(invitee_name)
    existing = membership(invitee, makerspace, status="active")
    activate = membership_services._activate_membership

    def revoke_before_lock(*args, **kwargs):
        MakerspaceMembership.objects.filter(pk=existing.pk).update(
            status="revoked", revoked_by=staff,
        )
        return activate(*args, **kwargs)

    monkeypatch.setattr(membership_services, "_activate_membership", revoke_before_lock)
    claimed = membership_services.claim_invitation(invitee, referral.pk)

    assert isinstance(claimed, MembershipRequest)
    assert claimed.requested_by_id == invitee.pk
    assert claimed.state == MembershipRequest.State.INVITED
    existing.refresh_from_db()
    assert existing.status == "revoked"
    assert existing.revoked_by_id == staff.pk


def test_open_join_leaves_a_claimed_staff_invitation_for_approval():
    makerspace = space("claimed-staff-open", membership_policy=Makerspace.MembershipPolicy.OPEN)
    staff = manager(makerspace, "claimed-staff-manager")
    invitee = user("claimed-staff-new")
    staff_role = role(makerspace, "inventory_manager")
    invitation = membership_services.invite_membership(staff, makerspace, invitee.email, staff_role)
    membership_services.claim_invitation(invitee, invitation.pk)

    with pytest.raises(ValidationError, match="waiting for staff approval"):
        membership_services.request_membership(invitee, makerspace)

    invitation.refresh_from_db()
    assert invitation.state == MembershipRequest.State.INVITED
    assert not MakerspaceMembership.objects.filter(makerspace=makerspace, user=invitee).exists()
    assert membership_services.approve_request(staff, invitation, staff_role).assigned_role == staff_role


def test_active_request_revocation_returns_and_audits_the_request_and_other_open_rows():
    makerspace = space("active-request-revocation", membership_policy=Makerspace.MembershipPolicy.REQUEST)
    staff = manager(makerspace, "request-revocation-manager")
    invitee = user("request-revocation-new")
    outcome = membership_services.request_membership(invitee, makerspace)
    request = MembershipRequest.objects.get(pk=outcome["request_id"])
    active = membership_services.approve_request(staff, request, role(makerspace, "member"))
    pending = membership_services.invite_membership(staff, makerspace, invitee.email, role(makerspace, "member"))

    revoked = membership_services.revoke_request(staff, request)
    assert isinstance(revoked, MembershipRequest) and revoked.state == MembershipRequest.State.REVOKED
    assert membership_services.revoke_request(staff, request).state == MembershipRequest.State.REVOKED
    active.refresh_from_db()
    pending.refresh_from_db()
    assert active.status == "revoked" and pending.state == MembershipRequest.State.REVOKED
    for row, prior in ((request, MembershipRequest.State.ACTIVE), (pending, MembershipRequest.State.INVITED)):
        entry = AuditLog.objects.get(
            action="membership.revoked", target_type=MembershipRequest._meta.label_lower, target_id=str(row.pk),
        )
        assert entry.meta["before"]["state"] == prior
        assert entry.meta["after"]["state"] == MembershipRequest.State.REVOKED


def test_failed_dues_charge_is_recoverable_from_the_activation_snapshot(monkeypatch):
    makerspace = _paid_space("recover-dues-at-activation", monkeypatch)
    staff = manager(makerspace, "recover-dues-manager")
    invitee = user("recover-dues-new")
    with patch("apps.makerspaces.membership_payments.create_payment", side_effect=RuntimeError("temporary write failure")):
        active = _activate_membership(staff, makerspace, invitee, role(makerspace, "member"), source="open")

    assert active.status == "active" and not _dues(active).exists()
    failure = AuditLog.objects.get(action=CHARGE_FAILED, target_id=str(active.pk), makerspace=makerspace)
    makerspace.membership_dues_amount = "27.00"
    makerspace.save(update_fields=["membership_dues_amount"])
    assert str(retry_followup(failure.pk)) == str(retry_followup(failure.pk))

    charge = _dues(active).get()
    assert charge.status == Payment.Status.PENDING and str(charge.amount) == "20.00"
    created = AuditLog.objects.get(action="payment.created", target_id=str(charge.pk))
    assert created.meta["activated_at"] == active.activated_at.isoformat()


def test_failed_dues_release_records_pending_charge_and_retry_ignores_newer_terminal_row(monkeypatch):
    from apps.payments.recovery import RELEASE_FAILED

    makerspace = _paid_space("recover-dues-on-revoke", monkeypatch)
    staff = manager(makerspace, "recover-dues-revoker")
    invitee = user("recover-dues-revoked")
    active = _activate_membership(staff, makerspace, invitee, role(makerspace, "member"), source="open")
    pending = _dues(active).get()
    terminal = Payment.objects.create(
        makerspace=makerspace, subject_type=Payment.SubjectType.MAKERSPACE_MEMBERSHIP,
        subject_id=active.pk, member=invitee, amount=pending.amount,
        currency=pending.currency, status=Payment.Status.CANCELED, created_by=staff,
    )
    with patch("apps.payments.recovery.release_payment", side_effect=RuntimeError("temporary write failure")):
        active = membership_services.revoke_membership(staff, active)
    assert active.status == "revoked"
    pending.refresh_from_db()
    assert pending.status == Payment.Status.PENDING
    failure = AuditLog.objects.get(action=RELEASE_FAILED, target_id=str(active.pk), makerspace=makerspace)
    assert failure.meta["payment_id"] == pending.pk
    assert failure.meta["amount"] == "20.00" and failure.meta["currency"] == pending.currency
    assert failure.meta["before"]["status"] == Payment.Status.PENDING
    assert retry_followup(failure.pk) == pending.pk
    pending.refresh_from_db()
    terminal.refresh_from_db()
    assert pending.status == terminal.status == Payment.Status.CANCELED
    canceled = AuditLog.objects.get(action="payment.canceled", target_id=str(pending.pk))
    assert canceled.meta["before"]["status"] == Payment.Status.PENDING
    assert canceled.meta["after"]["status"] == Payment.Status.CANCELED

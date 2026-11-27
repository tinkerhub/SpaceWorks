"""Flow-audit regressions: a successful membership action must change what people see.

Two gaps from the 2026-11 flow audit. A claimed (non-auto) invitation kept appearing as
claimable, so its Claim button "succeeded" forever and stacked duplicate audit rows; and
the staff console could publish a waiver but never read the live one back, so editing it
meant retyping blind and guessing an unused version label.
"""

import pytest

from apps.audit.models import AuditLog
from apps.makerspaces import membership_services
from apps.makerspaces.models import MakerspaceMembership, MembershipRequest
from tests.makerspaces.test_membership_j2 import (
    client_for,
    manager,
    membership,
    role,
    space,
    user,
)


pytestmark = pytest.mark.django_db


def _claimed_audits(invitation):
    return AuditLog.objects.filter(
        action="membership.invitation_claimed", target_id=str(invitation.pk)
    ).count()


def test_claimed_invitation_leaves_discovery_and_reads_as_pending():
    makerspace = space("audit-claim")
    actor = manager(makerspace)
    invitee = user("audit-claim-invitee")
    invitation = membership_services.invite_membership(
        actor, makerspace, invitee.email, role(makerspace, "member")
    )
    client = client_for(invitee)

    # Bound to the existing account at invite time, but not yet accepted.
    me = client.get("/api/v1/memberships/me").data
    assert me["requests"] == [{
        "makerspace": {"slug": makerspace.slug, "name": makerspace.name},
        "state": "invited", "kind": "invite", "claimed": False,
    }]

    claim = client.post(f"/api/v1/memberships/invitations/{invitation.id}/claim")
    assert claim.data == {"id": invitation.id, "outcome": "pending_approval"}

    # The visible state changed: nothing left to claim, and the row reads as pending.
    assert client.get("/api/v1/memberships/invitations").data == {"invitations": []}
    assert client.post(
        f"/api/v1/memberships/invitations/{invitation.id}/claim"
    ).status_code == 404
    assert client.get("/api/v1/memberships/me").data["requests"][0]["claimed"] is True
    assert _claimed_audits(invitation) == 1

    invitation.refresh_from_db()
    assert invitation.state == MembershipRequest.State.INVITED
    assert invitation.requested_by_id == invitee.pk

    # The manager's queue still approves it with the role it was sent with.
    approved = client_for(actor).post(
        f"/api/v1/admin/membership-requests/{invitation.id}/approve",
        {"role_id": role(makerspace, "member").id}, format="json",
    )
    assert approved.status_code == 200
    assert MakerspaceMembership.objects.get(makerspace=makerspace, user=invitee).status == "active"


def test_repeat_claim_through_the_service_is_a_no_op():
    makerspace = space("audit-claim-twice")
    actor = manager(makerspace)
    invitee = user("audit-claim-twice-invitee")
    invitation = membership_services.invite_membership(
        actor, makerspace, invitee.email, role(makerspace, "member")
    )

    membership_services.claim_invitation(invitee, invitation.pk)
    membership_services.claim_invitation(invitee, invitation.pk)

    assert _claimed_audits(invitation) == 1


def test_referral_claim_still_activates_immediately():
    makerspace = space("audit-referral", referrals_enabled=True)
    actor = manager(makerspace)
    invitee = user("audit-referral-invitee")
    invitation = membership_services.refer_membership(actor, makerspace, invitee.email)

    claimed = client_for(invitee).post(f"/api/v1/memberships/invitations/{invitation.id}/claim")

    assert claimed.data == {"id": invitation.id, "outcome": "active"}
    assert client_for(invitee).get("/api/v1/memberships/me").data["requests"][0]["state"] == "active"


def test_revoking_an_already_revoked_request_appends_no_second_audit_entry():
    makerspace = space("audit-revoke-twice")
    actor = manager(makerspace)
    invitation = membership_services.invite_membership(
        actor, makerspace, "nobody-yet@example.test", role(makerspace, "member")
    )
    client = client_for(actor)
    path = f"/api/v1/admin/membership-requests/{invitation.id}/revoke"

    assert client.post(path, {}, format="json").data["state"] == "revoked"
    assert client.post(path, {}, format="json").data["state"] == "revoked"
    assert AuditLog.objects.filter(
        action="membership.revoked", target_id=str(invitation.pk)
    ).count() == 1


def test_staff_can_read_publish_and_remove_the_live_waiver():
    makerspace = space("audit-waiver")
    client = client_for(manager(makerspace))
    path = f"/api/v1/admin/makerspaces/{makerspace.id}/waiver"

    assert client.get(path).data == {"has_waiver": False}
    assert client.put(path, {"version": "v1", "body": "Be safe."}, format="json").status_code == 200
    assert client.get(path).data == {"has_waiver": True, "version": "v1", "body": "Be safe."}
    assert client.put(path, {"clear": True}, format="json").data == {"has_waiver": False}
    assert client.get(path).data == {"has_waiver": False}


def test_waiver_read_is_manager_only_and_tenant_scoped():
    makerspace = space("audit-waiver-scope")
    foreign = space("audit-waiver-foreign")
    manager(makerspace)
    member = user("audit-waiver-member")
    membership(member, makerspace)
    foreign_manager = manager(foreign, "audit-waiver-foreign-manager")
    path = f"/api/v1/admin/makerspaces/{makerspace.id}/waiver"

    assert client_for(member).get(path).status_code in (403, 404)
    assert client_for(foreign_manager).get(path).status_code == 404

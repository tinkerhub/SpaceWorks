from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.contrib import admin
from django.db import close_old_connections
from django.test import RequestFactory

from apps.accounts import rbac
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.organizations import governance, services_invitations
from apps.organizations.exceptions import InvitationGrantChanged
from apps.organizations.models import Organization, OrganizationMakerspace, OrganizationMembership
from apps.organizations.services_profiles import update_profile
from tests.organizations.test_governance_invitations import setup_manager, user
from tests.return_helpers import make_space


pytestmark = pytest.mark.django_db


def test_invitation_rechecks_management_action_when_creator_still_holds_promised_grants():
    org, creator = setup_manager()
    invitation, token = services_invitations.create_invitation(
        org, actor=creator, governance_actions=[governance.MANAGE_ORGANIZATION_PROFILE],
        granted_actions=[rbac.Action.MANAGE_EVENTS],
    )
    OrganizationMembership.objects.filter(organization=org, user=creator).update(
        governance_actions=[governance.MANAGE_ORGANIZATION_PROFILE],
    )
    invitee = user("inviter-lost-management")

    with pytest.raises(InvitationGrantChanged):
        services_invitations.redeem_invitation(token, actor=invitee)

    invitation.refresh_from_db()
    assert invitation.redeemed_at is None
    assert not OrganizationMembership.objects.filter(organization=org, user=invitee).exists()


@pytest.mark.django_db(transaction=True)
def test_reciprocal_organization_redemptions_complete_without_lock_inversion():
    first, first_owner = setup_manager()
    second = Organization.objects.create(name="Second", slug="reciprocal-second")
    second_owner = user("reciprocal-second-owner")
    OrganizationMembership.objects.create(
        organization=second, user=second_owner,
        governance_actions=[governance.MANAGE_ORGANIZATION_MEMBERS],
    )
    _, first_token = services_invitations.create_invitation(
        first, actor=first_owner, governance_actions=[], granted_actions=[],
    )
    _, second_token = services_invitations.create_invitation(
        second, actor=second_owner, governance_actions=[], granted_actions=[],
    )
    start = Barrier(2)

    def redeem(token, actor_id):
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            start.wait(timeout=5)
            return services_invitations.redeem_invitation(token, actor=actor).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as workers:
        left = workers.submit(redeem, first_token, second_owner.pk)
        right = workers.submit(redeem, second_token, first_owner.pk)
        assert left.result(timeout=15) != right.result(timeout=15)

    entries = AuditLog.objects.filter(action="organization.invitation_redeemed")
    assert entries.count() == 2
    assert all(row.meta["before"] == row.meta["after"] == {
        "governance_actions": [], "granted_actions": [],
    } for row in entries)


def test_direct_link_and_parent_deletion_audit_each_authority_removal():
    space = make_space("organization-delete-audit")
    other = make_space("organization-cascade-audit")
    org, governor = setup_manager()
    link = OrganizationMakerspace.objects.create(
        organization=org, makerspace=space, relationship=OrganizationMakerspace.Relationship.MANAGER,
    )
    cascade = OrganizationMakerspace.objects.create(
        organization=org, makerspace=other, relationship=OrganizationMakerspace.Relationship.AFFILIATE,
    )
    link_id, cascade_id, org_id = link.pk, cascade.pk, org.pk
    staff = User.objects.create_superuser(username="org-delete-root", email="org-delete@example.test", password="x")
    request = RequestFactory().post("/control/")
    request.user = staff

    admin.site._registry[OrganizationMakerspace].delete_model(request, link)
    admin.site._registry[Organization].delete_queryset(request, Organization.objects.filter(pk=org_id))

    removals = AuditLog.objects.filter(action="organization.link_removed", actor=staff)
    assert set(removals.values_list("target_id", "makerspace_id")) == {
        (str(link_id), space.pk), (str(cascade_id), other.pk),
    }
    deleted = AuditLog.objects.get(action="organization.deleted", target_id=str(org_id), actor=staff)
    assert deleted.meta["before"]["links"] == [{"id": cascade_id, "makerspace_id": other.pk}]
    grant = AuditLog.objects.get(action="organization.membership_deleted", actor=staff, meta__user_id=governor.pk)
    assert grant.meta["before"]["granted_actions"] == [rbac.Action.MANAGE_EVENTS]
    assert not Organization.objects.filter(pk=org_id).exists()


def test_organization_profile_audit_records_visibility_transition():
    org, actor = setup_manager()
    update_profile(org, actor=actor, public_profile_enabled=not org.public_profile_enabled)
    event = AuditLog.objects.get(action="organization.profile_updated", actor=actor)
    assert event.meta["before"]["public_profile_enabled"] is org.public_profile_enabled
    assert event.meta["after"]["public_profile_enabled"] is not org.public_profile_enabled

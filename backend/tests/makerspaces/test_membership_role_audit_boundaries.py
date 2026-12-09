import pytest
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.makerspaces import membership_services, role_services
from apps.makerspaces.admin_staff_membership import StaffMembershipForm, audit_staff_membership
from apps.makerspaces.models import MembershipRequest
from tests.makerspaces.test_membership_j2 import client_for, manager, membership, role, space, user


pytestmark = pytest.mark.django_db


def test_direct_staff_creation_refuses_an_empty_role_and_legacy_revoke_audits_once():
    makerspace = space("staff-membership-routes")
    actor = manager(makerspace)
    person = user("staff-route-target")
    target = membership(person, makerspace, "inventory_manager")
    client = client_for(actor)
    create_url = reverse("admin-membership-list-create", args=[makerspace.pk])
    response = client.post(
        create_url, {"username": person.username, "role_id": role(makerspace, "member").pk},
        format="json",
    )
    assert response.status_code == 400 and "role_id" in response.data
    target.refresh_from_db()
    assert target.assigned_role.slug == "inventory_manager"
    missing = client.post(
        create_url, {"username": "must-not-create-a-user", "role_id": role(makerspace, "member").pk},
        format="json",
    )
    assert missing.status_code == 400
    assert not type(person).objects.filter(username="must-not-create-a-user").exists()

    revoke_url = reverse("admin-membership-revoke", args=[target.pk])
    assert client.delete(revoke_url).status_code == 204
    assert client.delete(revoke_url).status_code == 204
    entry = AuditLog.objects.get(
        action="staff.membership_revoked", makerspace=makerspace, target_id=str(person.pk),
    )
    assert entry.actor_id == actor.pk
    assert entry.meta["before"] == {"status": "active"}
    assert entry.meta["after"] == {"status": "revoked"}


def test_role_crud_records_grants_rename_and_canonical_deleted_target():
    makerspace = space("role-crud-history")
    actor = manager(makerspace)
    grants = [rbac.Action.VIEW_INVENTORY]
    created = role_services.create_role(
        makerspace=makerspace, actor=actor, name="Desk", granted_actions=grants,
    )
    updated = role_services.update_role(
        makerspace=makerspace, role=created, actor=actor, name="Desk Lead", granted_actions=[],
    )
    identifier = str(updated.pk)
    role_services.delete_role(makerspace=makerspace, role=updated, actor=actor)

    initial = {"name": "Desk", "slug": "desk", "granted_actions": grants}
    final = {"name": "Desk Lead", "slug": "desk-lead", "granted_actions": []}
    for action, before, after in [
        ("role.created", None, initial),
        ("role.updated", initial, final),
        ("role.deleted", final, None),
    ]:
        entry = AuditLog.objects.get(action=action, makerspace=makerspace, target_id=identifier)
        assert entry.actor_id == actor.pk
        assert entry.target_type == "makerspaces.makerspacerole"
        assert entry.meta["before"] == before and entry.meta["after"] == after


def test_role_assignment_rechecks_membership_status_and_audits_once():
    makerspace = space("membership-role-history")
    actor = manager(makerspace)
    person = user("membership-assignment-target")
    original = membership(person, makerspace)
    new_role = role(makerspace, "inventory_manager")

    membership_services.change_role(actor, original, new_role)
    membership_services.change_role(actor, original, new_role)
    entry = AuditLog.objects.get(action="staff.role_assigned", makerspace=makerspace, target_id=str(person.pk))
    assert entry.meta["before"]["assigned_role_id"] == original.assigned_role_id
    assert entry.meta["after"]["assigned_role_id"] == new_role.pk
    assert not AuditLog.objects.filter(action="membership.role_changed", makerspace=makerspace).exists()

    membership_services.revoke_membership(actor, original)
    assert original.status == "active"  # the stale instance never observed revocation
    with pytest.raises(ValidationError, match="Only active memberships"):
        membership_services.change_role(actor, original, role(makerspace, "member"))


def test_approval_rechecks_stale_role_grants_and_revocation_checks_live_authority():
    makerspace = space("membership-locked-authority")
    actor = manager(makerspace)
    person = user("membership-approval-target")
    outcome = membership_services.request_membership(person, makerspace)
    item = MembershipRequest.objects.get(pk=outcome["request_id"])
    selected = role(makerspace, "inventory_manager")
    type(selected).objects.filter(pk=selected.pk).update(granted_actions=[rbac.Action.MANAGE_MAKERSPACE])
    with pytest.raises(PermissionDenied):
        membership_services.approve_request(actor, item, selected)
    item.refresh_from_db()
    assert item.state == MembershipRequest.State.REQUESTED

    target = membership(person, makerspace, can_refer=True, can_verify=True)
    actor.makerspace_memberships.filter(makerspace=makerspace).update(status="revoked")
    with pytest.raises(PermissionDenied):
        membership_services.revoke_membership(actor, target)
    with pytest.raises(PermissionDenied):
        membership_services.revoke_request(actor, item)
    target.refresh_from_db()
    assert target.status == "active" and target.can_refer and target.can_verify


def test_native_staff_form_audits_the_role_and_status_before_regrant():
    makerspace = space("native-membership-audit")
    actor = manager(makerspace)
    person = user("native-membership-target")
    target = membership(person, makerspace, "inventory_manager", status="revoked")
    before = {"status": "revoked", "legacy_role": target.role, "assigned_role_id": target.assigned_role_id}
    new_role = role(makerspace, "machine_manager")
    form = StaffMembershipForm(data={"assigned_role": new_role.pk}, instance=target)
    assert form.is_valid(), form.errors
    updated = form.save()
    audit_staff_membership(actor, updated, created=False)

    change = AuditLog.objects.get(action="staff.membership_updated", makerspace=makerspace, target_id=str(person.pk))
    assert change.meta["before"] == before
    assert change.meta["after"] == {
        "status": "active", "legacy_role": new_role.legacy_role, "assigned_role_id": new_role.pk,
    }



def test_activation_audits_every_swept_request_and_delegations_cleared_on_rejoin():
    makerspace = space("membership-activation-sweep")
    actor = manager(makerspace)
    person = user("membership-sweep-target")
    current = membership(person, makerspace, status="revoked", can_refer=True, can_verify=True)
    driving = MembershipRequest.objects.create(
        makerspace=makerspace, user=person, kind=MembershipRequest.Kind.REQUEST,
        state=MembershipRequest.State.REQUESTED,
    )
    secondary = MembershipRequest.objects.create(
        makerspace=makerspace, invite_email=person.email, kind=MembershipRequest.Kind.INVITE,
        state=MembershipRequest.State.INVITED,
    )
    result = membership_services.approve_request(actor, driving, role(makerspace, "member"))
    assert result.pk == current.pk and result.status == "active"

    for row, previous in [(driving, "requested"), (secondary, "invited")]:
        audit = AuditLog.objects.get(action="membership.request_activated", target_id=str(row.pk))
        assert audit.actor_id == actor.pk and audit.makerspace_id == makerspace.pk
        assert audit.meta["membership_id"] == current.pk
        assert audit.meta["before"]["state"] == previous
        assert audit.meta["after"]["state"] == "active"
    approval = AuditLog.objects.get(action="membership.approved", target_id=str(current.pk))
    assert approval.meta["before"]["can_refer"] and approval.meta["before"]["can_verify"]
    assert not approval.meta["after"]["can_refer"] and not approval.meta["after"]["can_verify"]

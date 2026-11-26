"""EDIT_INVENTORY, MANAGE_QR and ISSUE_DIRECT_LOAN each imply VIEW_INVENTORY.

Every console surface those three unlock loads a VIEW_INVENTORY endpoint first, so a
custom role holding one of them alone used to get tabs that 403 on open. The implication is
resolved by `rbac.expand_implied_actions`, not stored, so no role row changes.
"""

import pytest
from rest_framework.test import APIClient

from apps.accounts import rbac
from apps.accounts.models import User
from apps.makerspaces import role_services
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.organizations.models import (
    Organization,
    OrganizationMakerspace,
    OrganizationMembership,
)


pytestmark = pytest.mark.django_db

IMPLYING = (
    rbac.Action.EDIT_INVENTORY,
    rbac.Action.MANAGE_QR,
    rbac.Action.ISSUE_DIRECT_LOAN,
)


def dash(action):
    return action.replace("_", "-")


def make_user(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="password",
        access_status=User.AccessStatus.ACTIVE,
    )


def make_space(slug):
    return Makerspace.objects.create(name=slug.title(), slug=slug)


def member_with(makerspace, username, actions):
    user = make_user(username)
    role = MakerspaceRole.objects.create(
        makerspace=makerspace, name=username, slug=username, granted_actions=list(actions),
    )
    MakerspaceMembership.objects.create(
        makerspace=makerspace, user=user,
        role=MakerspaceMembership.Role.CUSTOM, assigned_role=role,
    )
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.parametrize("action", IMPLYING)
def test_action_alone_confers_view_inventory_by_check_and_by_scope(action):
    makerspace = make_space(f"implied-{dash(action)}")
    user = member_with(makerspace, f"implied-{dash(action)}-user", [action])

    assert rbac.Action.VIEW_INVENTORY in rbac.expand_implied_actions({action})
    assert action in rbac.actions_satisfying(rbac.Action.VIEW_INVENTORY)
    assert rbac.can(user, rbac.Action.VIEW_INVENTORY, makerspace.id)
    # The query-level path (JSON containment over stored grants) must agree with `can`,
    # or the role passes the object check and then lists nothing.
    assert rbac.makerspaces_for_action(user, rbac.Action.VIEW_INVENTORY) == {makerspace.id}
    # Implication is one-way: viewing never brings the stronger action along.
    assert not rbac.can(
        member_with(makerspace, f"viewer-{dash(action)}", [rbac.Action.VIEW_INVENTORY]),
        action, makerspace.id,
    )


@pytest.mark.parametrize("action", IMPLYING)
def test_org_grant_of_action_alone_confers_view_inventory(action):
    makerspace = make_space(f"implied-org-{dash(action)}")
    organization = Organization.objects.create(name=f"Org {action}", slug=f"org-{dash(action)}")
    OrganizationMakerspace.objects.create(
        organization=organization, makerspace=makerspace,
        relationship=OrganizationMakerspace.Relationship.MANAGER,
    )
    user = make_user(f"implied-org-{dash(action)}-user")
    OrganizationMembership.objects.create(
        organization=organization, user=user, granted_actions=[action],
    )

    assert rbac.can(user, rbac.Action.VIEW_INVENTORY, makerspace.id)
    assert rbac.makerspaces_for_action(user, rbac.Action.VIEW_INVENTORY) == {makerspace.id}


def test_handout_only_reading_is_unchanged():
    makerspace = make_space("implied-handout")
    direct_only = member_with(makerspace, "implied-direct-only", [rbac.Action.ISSUE_DIRECT_LOAN])
    editor = member_with(makerspace, "implied-editor", [rbac.Action.EDIT_INVENTORY])
    qr = member_with(makerspace, "implied-qr", [rbac.Action.MANAGE_QR])

    # VIEW_INVENTORY is itself a handout action, so a direct-loan desk stays narrow...
    assert rbac.is_handout_only(direct_only, makerspace.id)
    # ...and gaining VIEW_INVENTORY does not make a non-handout role read as one.
    assert not rbac.is_handout_only(editor, makerspace.id)
    assert not rbac.is_handout_only(qr, makerspace.id)


@pytest.mark.parametrize("action", IMPLYING)
def test_space_manager_can_create_a_role_holding_only_the_action(action):
    makerspace = make_space(f"implied-create-{dash(action)}")
    manager = member_with(
        makerspace, f"implied-create-{dash(action)}-manager",
        [rbac.Action.MANAGE_MAKERSPACE, *IMPLYING, rbac.Action.VIEW_INVENTORY],
    )

    role = role_services.create_role(
        makerspace=makerspace, actor=manager, name=f"Only {action}", granted_actions=[action],
    )

    # Stored exactly as granted; the implied action is resolved at read time.
    assert role.granted_actions == [action]


def test_ceiling_admits_a_role_whose_implied_action_the_granter_holds_only_by_implication():
    makerspace = make_space("implied-ceiling")
    # The granter's own VIEW_INVENTORY is implied, never stored: the ceiling compares
    # stored grants against the granter's EXPANDED actions, so this must not 403.
    manager = member_with(
        makerspace, "implied-ceiling-manager",
        [rbac.Action.MANAGE_MAKERSPACE, rbac.Action.EDIT_INVENTORY],
    )
    role = role_services.create_role(
        makerspace=makerspace, actor=manager, name="Viewer",
        granted_actions=[rbac.Action.VIEW_INVENTORY],
    )
    assert role.granted_actions == [rbac.Action.VIEW_INVENTORY]


def test_edit_only_role_loads_the_inventory_backed_lists():
    makerspace = make_space("implied-http")
    client = client_for(member_with(makerspace, "implied-http-editor", [rbac.Action.EDIT_INVENTORY]))

    assert client.get(f"/api/v1/admin/makerspace/{makerspace.id}/inventory").status_code == 200
    assert client.get(f"/api/v1/admin/makerspace/{makerspace.id}/categories").status_code == 200
    assert client.get(
        "/api/v1/admin/inventory/needs-fix", {"makerspace": makerspace.id}
    ).status_code == 200


def test_auth_payload_carries_the_implied_action():
    makerspace = make_space("implied-payload")
    user = member_with(makerspace, "implied-payload-user", [rbac.Action.MANAGE_QR])

    me = client_for(user).get("/api/v1/auth/me")

    assert me.status_code == 200
    row = next(row for row in me.data["makerspaces"] if row["id"] == makerspace.id)
    assert row["actions"] == sorted({rbac.Action.MANAGE_QR, rbac.Action.VIEW_INVENTORY})

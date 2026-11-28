"""Reading a makerspace's settings row: VIEW_INVENTORY or MANAGE_MAKERSPACE.

Settings is a MANAGE_MAKERSPACE page that loads the full row from the staff makerspace
list (and the detail route). A custom role holding MANAGE_MAKERSPACE without
VIEW_INVENTORY used to get a 404 on detail and the slim switcher row on the list, so its
Settings page could not load. Writes stay MANAGE_MAKERSPACE-only and other spaces stay
out of reach.
"""

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.rbac import Action
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole
from tests.return_helpers import authenticated_client, make_space, make_user

pytestmark = pytest.mark.django_db


def _actor(space, username, actions):
    role = MakerspaceRole.objects.create(
        makerspace=space, name=username, slug=username, granted_actions=list(actions)
    )
    user = make_user(username, access_status=User.AccessStatus.ACTIVE)
    MakerspaceMembership.objects.create(
        user=user, makerspace=space, role=MakerspaceMembership.Role.CUSTOM, assigned_role=role
    )
    return authenticated_client(user)


def _detail(space):
    return reverse("admin-makerspace", kwargs={"pk": space.pk})


def _listed_row(client, space):
    response = client.get(reverse("admin-makerspaces"))
    assert response.status_code == 200
    return next(row for row in response.data if row["id"] == space.pk)


def test_manage_makerspace_alone_reads_the_full_settings_row():
    space = make_space("settings-read-manage")
    client = _actor(space, "settings-read-manage", [Action.MANAGE_MAKERSPACE])

    detail = client.get(_detail(space))
    assert detail.status_code == 200
    assert detail.data["public_api_key"] == space.public_api_key
    assert "public_api_key" in _listed_row(client, space)


def test_view_inventory_alone_still_reads_but_cannot_write():
    space = make_space("settings-read-view")
    client = _actor(space, "settings-read-view", [Action.VIEW_INVENTORY])

    assert client.get(_detail(space)).status_code == 200
    assert "public_api_key" in _listed_row(client, space)
    patched = client.patch(_detail(space), {"name": "Renamed"}, format="json")
    assert patched.status_code == 404
    space.refresh_from_db()
    assert space.name == "settings-read-view"


def test_neither_action_keeps_the_slim_row_and_no_detail():
    space = make_space("settings-read-neither")
    client = _actor(space, "settings-read-neither", [Action.MANAGE_EVENTS])

    assert client.get(_detail(space)).status_code == 404
    assert "public_api_key" not in _listed_row(client, space)


def test_manage_makerspace_in_one_space_reads_no_other_space():
    space = make_space("settings-read-own")
    other = make_space("settings-read-other")
    client = _actor(space, "settings-read-own", [Action.MANAGE_MAKERSPACE])

    assert client.get(_detail(other)).status_code == 404

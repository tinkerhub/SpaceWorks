"""`/auth/me` carries `can_see_machines` so the console gates the Machines tab on it.

The flag is the batched twin of `machines.access.can_see_machines`, which the machine
list and machine-type list already enforce. It must be True for every role that sees
Machines today (space managers, seeded and legacy Machine Managers, linked custom roles,
type managers, operators) and False only where the server refuses the list: a machine
role whose scope reaches nothing.
"""

import pytest

from apps.accounts.models import User
from apps.accounts.rbac import Action
from apps.machines import access
from apps.machines.models import (
    Machine,
    MachineOperator,
    MachineType,
    RoleMachineTypeScope,
)
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole
from tests.return_helpers import authenticated_client, make_space, make_user

pytestmark = pytest.mark.django_db


def _member(space, username, *, role=None, legacy=None):
    user = make_user(username, access_status=User.AccessStatus.ACTIVE)
    MakerspaceMembership.objects.create(
        user=user,
        makerspace=space,
        role=legacy or MakerspaceMembership.Role.CUSTOM,
        assigned_role=role,
    )
    return user


def _custom(space, username, actions, types=()):
    role = MakerspaceRole.objects.create(
        makerspace=space, name=username, slug=username, granted_actions=list(actions)
    )
    for machine_type in types:
        RoleMachineTypeScope.objects.create(role=role, machine_type=machine_type)
    return _member(space, username, role=role)


def _flag(actor, space):
    response = authenticated_client(actor).get("/api/v1/auth/me")
    assert response.status_code == 200
    return next(m for m in response.data["makerspaces"] if m["id"] == space.pk)[
        "can_see_machines"
    ]


@pytest.fixture
def lab():
    # Built-in types exist before the space so its seeded Machine Manager gets links.
    MachineType.objects.create(
        slug="csm-builtin-printer", name="Printer", is_builtin=True,
        managing_action=Action.MANAGE_PRINTING,
    )
    space = make_space("csm-lab")
    lasers = MachineType.objects.create(makerspace=space, slug="csm-laser", name="Laser")
    laser = Machine.objects.create(makerspace=space, machine_type=lasers, name="Laser")
    return {"space": space, "lasers": lasers, "laser": laser}


def _seeded(space, slug, legacy):
    return _member(
        space,
        f"csm-{slug}",
        role=MakerspaceRole.objects.get(makerspace=space, slug=slug),
        legacy=legacy,
    )


def test_every_role_that_sees_machines_today_keeps_the_tab(lab):
    space = lab["space"]
    operator = _member(space, "csm-operator", role=MakerspaceRole.objects.get(makerspace=space, slug="member"))
    MachineOperator.objects.create(
        machine=lab["laser"], user=operator, access_level=MachineOperator.AccessLevel.OPERATE
    )
    keep = {
        "space manager": _seeded(space, "space_manager", MakerspaceMembership.Role.SPACE_MANAGER),
        "seeded machine manager": _seeded(space, "machine_manager", MakerspaceMembership.Role.MACHINE_MANAGER),
        "legacy machine manager": _member(space, "csm-legacy", legacy=MakerspaceMembership.Role.MACHINE_MANAGER),
        "linked custom role": _custom(space, "csm-linked", [Action.MANAGE_MACHINES], [lab["lasers"]]),
        "type manager": _custom(space, "csm-printing", [Action.MANAGE_PRINTING]),
        "operator": operator,
    }
    for name, actor in keep.items():
        assert access.can_see_machines(actor, space.pk) is True, name
        assert _flag(actor, space) is True, name


def test_a_machine_role_scoped_to_nothing_loses_the_tab_the_server_refuses(lab):
    space = lab["space"]
    empty = _custom(space, "csm-empty", [Action.MANAGE_MACHINES])

    assert _flag(empty, space) is False
    response = authenticated_client(empty).get(f"/api/v1/admin/makerspace/{space.pk}/machines")
    assert response.status_code == 403


def test_roles_without_machine_authority_report_false(lab):
    space = lab["space"]
    inventory = _seeded(space, "inventory_manager", MakerspaceMembership.Role.INVENTORY_MANAGER)

    assert access.can_see_machines(inventory, space.pk) is False
    assert _flag(inventory, space) is False

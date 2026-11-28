"""The console's type-wide stock flags report exactly what the pool endpoints enforce.

`can_manage_type_pools` (machine-type list) and `can_change` (each pool) are how the staff
console hides type-wide pool controls from a role linked to single machines. Each flag is
asserted against the real endpoint outcome, so a flag that says "allowed" while the
endpoint 403s -- a button that renders and then fails -- cannot come back.
"""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.machines.models import MachineConsumablePool
from tests.machines.test_machine_scope_authorization import _manager
from tests.machines.test_machine_scope_surfaces import client_for, lab  # noqa: F401 -- fixture
from tests.return_helpers import make_member

pytestmark = pytest.mark.django_db


def _pool(space, **scope):
    return MachineConsumablePool.objects.create(
        makerspace=space, material="Stock", initial_grams="100", remaining_grams="80", **scope,
    )


def _type_flag(user, space, machine_type):
    rows = client_for(user).get(reverse("admin-machine-types", args=[space.pk])).data
    return {row["id"]: row for row in rows}[machine_type.pk]["can_manage_type_pools"]


def _pool_flags(user, space):
    rows = client_for(user).get(reverse("admin-machine-service-printer-pools", args=[space.pk])).data
    return {row["id"]: row["can_change"] for row in rows}


def _adjust(user, pool):
    return client_for(user).post(
        reverse("admin-machine-service-printer-pool-adjustments", args=[pool.pk]),
        {"quantity_delta": "1", "reason": "Count"}, format="json",
    ).status_code


def _create_type_wide(user, space, machine_type):
    return client_for(user).post(
        reverse("admin-machine-service-printer-pools", args=[space.pk]),
        {"machine_type_id": machine_type.pk, "material": "Sheet", "quantity": "5"}, format="json",
    ).status_code


@pytest.fixture
def actors(lab):
    space = lab["space"]
    return {
        "single": _manager(space, "single-press-flag", machine=lab["printer"]),
        "type": lab["printer_mgr"],
        "space_manager": make_member("flag-space-manager", space),
    }


@pytest.mark.parametrize("who, allowed", [("single", False), ("type", True), ("space_manager", True)])
def test_type_flag_and_pool_flag_match_the_endpoints(lab, actors, who, allowed):
    space, printer_type, user = lab["space"], lab["printer_type"], actors[who]
    type_wide = _pool(space, machine_type=printer_type)
    own = _pool(space, machine=lab["printer"])
    shared = _pool(space)

    assert _type_flag(user, space, printer_type) is allowed
    flags = _pool_flags(user, space)
    assert flags[type_wide.pk] is allowed
    assert flags[own.pk] is True and flags[shared.pk] is True

    assert _adjust(user, type_wide) == (200 if allowed else 403)
    assert _adjust(user, own) == 200
    assert _adjust(user, shared) == 200
    assert _create_type_wide(user, space, printer_type) == (201 if allowed else 403)


def test_single_machine_role_can_still_create_stock_for_its_own_machine(lab, actors):
    space = lab["space"]
    response = client_for(actors["single"]).post(
        reverse("admin-machine-service-printer-pools", args=[space.pk]),
        {"machine_id": lab["printer"].pk, "material": "Own sheet", "quantity": "5"}, format="json",
    )
    assert response.status_code == 201, response.data
    assert response.data["can_change"] is True
    row = MachineConsumablePool.objects.get(pk=response.data["id"])
    assert (row.machine_id, row.machine_type_id, row.remaining_grams) == (lab["printer"].pk, None, Decimal("5.00"))


def test_refused_type_wide_create_writes_nothing(lab, actors):
    before = MachineConsumablePool.objects.count()
    assert _create_type_wide(actors["single"], lab["space"], lab["printer_type"]) == 403
    assert MachineConsumablePool.objects.count() == before

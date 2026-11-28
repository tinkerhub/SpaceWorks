"""Changing TYPE-WIDE stock needs a link to the whole type; one machine link only reads it."""

from decimal import Decimal

import pytest
from django.urls import reverse

from apps.machines.models import MachineConsumablePool
from tests.machines.test_machine_scope_authorization import _manager
from tests.machines.test_machine_scope_surfaces import client_for, lab  # noqa: F401 -- fixture

pytestmark = pytest.mark.django_db


def _pool(space, **scope):
    return MachineConsumablePool.objects.create(
        makerspace=space, material="Stock", initial_grams="100", remaining_grams="80", **scope,
    )


def _adjust(user, pool):
    return client_for(user).post(
        reverse("admin-machine-service-printer-pool-adjustments", args=[pool.pk]),
        {"quantity_delta": "10", "reason": "Restocked"}, format="json",
    )


def _publish(user, pool):
    return client_for(user).patch(
        reverse("admin-machine-service-printer-pool-detail", args=[pool.pk]),
        {"is_public": False}, format="json",
    )


def test_a_machine_linked_role_can_read_but_not_change_type_wide_stock(lab):
    pool = _pool(lab["space"], machine_type=lab["printer_type"])
    single = _manager(lab["space"], "single-printer-pool", machine=lab["printer"])

    detail = client_for(single).get(reverse("admin-machine-service-printer-pool-detail", args=[pool.pk]))
    assert detail.status_code == 200
    assert _adjust(single, pool).status_code == 403
    assert _publish(single, pool).status_code == 403

    pool.refresh_from_db()
    assert (pool.remaining_grams, pool.is_public) == (Decimal("80.00"), True)


def test_a_type_linked_role_still_changes_type_wide_stock(lab):
    pool = _pool(lab["space"], machine_type=lab["printer_type"])

    assert _adjust(lab["printer_mgr"], pool).status_code == 200
    assert _publish(lab["printer_mgr"], pool).status_code == 200


def test_a_machine_linked_role_still_changes_its_own_machine_stock(lab):
    pool = _pool(lab["space"], machine=lab["printer"])
    single = _manager(lab["space"], "single-printer-own-pool", machine=lab["printer"])

    assert _adjust(single, pool).status_code == 200
    pool.refresh_from_db()
    assert pool.remaining_grams == Decimal("90.00")

"""A custom type's unit change serializes with reservations exactly as a built-in override does."""

import pytest
from django.urls import reverse

from apps.admin_api import views_machine_types
from apps.machines.models import MachineConsumablePool, MachineType
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


def _patch(manager, space, kind, body):
    return authenticated_client(manager).patch(
        reverse("admin-machine-type-detail", kwargs={"makerspace_id": space.pk, "pk": kind.pk}), body, format="json",
    )


def _custom(slug):
    space = make_space(slug)
    space.enabled_modules = sorted({*(space.enabled_modules or []), "machines"})
    space.save(update_fields=["enabled_modules"])
    manager = make_member(f"{slug}-manager", space)
    kind = MachineType.objects.create(
        makerspace=space, slug=slug, name="Badges", capability_config={"metering_unit": "count", "requires_booking": False},
    )
    return space, manager, kind


def test_a_config_change_locks_the_types_pools_before_the_in_flight_check(monkeypatch):
    space, manager, kind = _custom("patch-lock-pools")
    calls = []
    real = views_machine_types.lock_type_pools
    monkeypatch.setattr(views_machine_types, "lock_type_pools", lambda t, m: calls.append((t.pk, m)) or real(t, m))

    response = _patch(manager, space, kind, {"capability_config": {"metering_unit": "length", "requires_booking": False}})

    assert response.status_code == 200
    assert calls == [(kind.pk, space.pk)]


def test_a_rename_alone_takes_no_pool_locks(monkeypatch):
    space, manager, kind = _custom("patch-lock-rename")
    calls = []
    monkeypatch.setattr(views_machine_types, "lock_type_pools", lambda *args: calls.append(args))

    assert _patch(manager, space, kind, {"name": "Buttons"}).status_code == 200
    assert calls == []


def test_a_unit_change_is_still_refused_while_pools_hold_the_old_unit():
    space, manager, kind = _custom("patch-lock-refused")
    MachineConsumablePool.objects.create(
        makerspace=space, machine_type=kind, unit="count", material="Blanks", initial_grams="10", remaining_grams="10",
    )

    response = _patch(manager, space, kind, {"capability_config": {"metering_unit": "length", "requires_booking": False}})

    assert response.status_code == 400
    kind.refresh_from_db()
    assert kind.capability_config["metering_unit"] == "count"

"""Retiring a pool withdraws its stock; it must not queue a restock for it."""

import pytest

from apps.machines.models import MachineConsumableAdjustment, MachineType
from apps.machines.service_consumable_pools import correct_pool, create_pool, retire_pool
from apps.procurement.models import ToBuyItem
from tests.return_helpers import make_space, make_user

pytestmark = pytest.mark.django_db


def _pool(slug):
    space, actor = make_space(slug), make_user(f"{slug}-actor")
    resin = MachineType.objects.get(makerspace__isnull=True, slug="resin_printer")
    pool = create_pool(space, actor, material="Grey", initial_grams="100", low_threshold_grams="50", machine_type=resin)
    return actor, pool


def test_retiring_a_pool_with_a_threshold_flags_no_restock():
    actor, pool = _pool("retire-no-restock")

    retire_pool(pool, actor, reason="Expired resin")

    pool.refresh_from_db()
    assert (pool.is_active, pool.remaining_grams) == (False, 0)
    assert MachineConsumableAdjustment.objects.filter(
        consumable_pool=pool, kind=MachineConsumableAdjustment.Kind.RETIRE
    ).exists()
    assert not ToBuyItem.objects.filter(source_pool=pool).exists()


def test_drawing_a_live_pool_below_its_threshold_still_flags_a_restock():
    actor, pool = _pool("retire-control-restock")

    correct_pool(pool, actor, quantity_delta="-60", reason="Used")

    assert ToBuyItem.objects.filter(source_pool=pool).exists()

"""Typed manual usage obeys the same retired-machine rule as plain usage logging."""

import pytest
from rest_framework.exceptions import ValidationError

from apps.machines.models import Machine, MachineType, MachineUsageEntry
from apps.machines.service_consumable_pools import log_typed_manual_usage
from tests.return_helpers import make_space, make_user

pytestmark = pytest.mark.django_db


def test_typed_manual_usage_on_a_retired_machine_is_refused():
    space, actor = make_space("typed-usage-retired"), make_user("typed-usage-retired-actor")
    kind = MachineType.objects.create(
        makerspace=space, slug="typed-retired", name="Laser",
        capability_config={"metering_unit": "minutes", "requires_booking": False},
    )
    machine = Machine.objects.create(makerspace=space, machine_type=kind, name="Old laser", is_active=False)

    with pytest.raises(ValidationError, match="retired"):
        log_typed_manual_usage(machine, actor, duration_minutes=10, outcome="success", percent_complete=100)

    assert not MachineUsageEntry.objects.filter(machine=machine).exists()

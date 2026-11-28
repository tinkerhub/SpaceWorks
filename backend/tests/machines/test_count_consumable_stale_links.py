"""A count consumable whose product changed after linking is refused with a 400, never a 500."""

import pytest
from rest_framework.exceptions import ValidationError

from apps.inventory.models import InventoryProduct, TrackingMode
from apps.machines import role_scope, services_consumables
from apps.machines.models import Machine, MachineServiceRequest, MachineType
from apps.machines.service_errors import ServiceConsumptionInvalid
from apps.machines.service_workflow import accept, complete, start, submit
from tests.return_helpers import make_member, make_space

pytestmark = pytest.mark.django_db

STALE = {
    "archived": {"is_archived": True},
    "asset_tracked": {"tracking_mode": TrackingMode.INDIVIDUAL},
}


def _linked(slug):
    space = make_space(slug)
    manager = make_member(f"{slug}-manager", space)
    kind = MachineType.objects.create(
        makerspace=space, slug=slug, name=slug.title(),
        capability_config={"metering_unit": "minutes", "requires_booking": False},
    )
    machine = Machine.objects.create(makerspace=space, machine_type=kind, name="Mill")
    product = InventoryProduct.objects.create(makerspace=space, name="End mills", total_quantity=9, available_quantity=9)
    row = services_consumables.link_consumable(machine, manager, measurement="count", product=product)
    return manager, machine, product, row


def _make_stale(product, change):
    InventoryProduct.objects.filter(pk=product.pk).update(**STALE[change])


@pytest.mark.parametrize("change", sorted(STALE))
def test_logging_use_against_a_stale_product_link_is_a_validation_error(change):
    manager, machine, product, row = _linked(f"stale-log-{change.replace('_', '-')}")
    _make_stale(product, change)

    with pytest.raises(ValidationError, match="Update this consumable's link"):
        services_consumables.log_consumption(machine, manager, row, "1")

    product.refresh_from_db()
    assert product.available_quantity == 9


@pytest.mark.parametrize("change", sorted(STALE))
def test_job_completion_against_a_stale_product_link_is_refused_and_the_job_stays_running(change):
    manager, machine, product, row = _linked(f"stale-job-{change.replace('_', '-')}")
    job = submit(machine, manager, actor=manager, requester_name="R", contact_email="r@test", contact_phone="1", title="Cut")
    accept(job, manager)
    start(job, manager, role_scope.EXEMPT, machine_id=machine.pk)
    _make_stale(product, change)

    with pytest.raises(ServiceConsumptionInvalid, match="Update this consumable's link"):
        complete(job, manager, actual_minutes=3, consumptions=[{"machine_consumable_id": row.pk, "quantity": "1"}])

    job.refresh_from_db()
    product.refresh_from_db()
    assert (job.status, product.available_quantity) == (MachineServiceRequest.Status.IN_PROGRESS, 9)

"""Machine consumable logging is the one stock debit a machine role makes. Count mode
spends available stock through the adjustment ledger, never reserved stock, and stops the
moment the linked item is archived or converted to unit tracking."""

import pytest

from apps.audit.models import AuditLog
from apps.machines.models import Machine, MachineConsumable, MachineType
from apps.operations.models import InventoryAdjustment
from tests.inventory_edit_flows.helpers import (
    API,
    accept,
    assert_invariant,
    convert_to_quantity,
    convert_to_units,
    make_machine_manager,
    make_role_user,
    patch_product,
    pending_request,
    quantity_product,
    state,
    unit_product,
)
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


def _machine(space):
    kind = MachineType.objects.create(
        makerspace=space, slug="mill", name="Mill",
        capability_config={"metering_unit": "minutes", "requires_booking": False},
    )
    return Machine.objects.create(makerspace=space, machine_type=kind, name="Mill")


def _link(user, machine, product):
    return authenticated_client(user).post(
        f"{API}/machines/{machine.pk}/consumables",
        {"measurement": "count", "product_id": product.pk},
        format="json",
    )


def _log(user, machine, row_id, quantity):
    return authenticated_client(user).post(
        f"{API}/machines/{machine.pk}/consumables/{row_id}/log", {"quantity": str(quantity)}, format="json",
    )


def _linked(slug, total=6):
    space = make_space(slug)
    manager = make_member(f"{slug}-sm", space)
    machine = _machine(space)
    product = quantity_product(space, name="End mills", total=total)
    linked = _link(manager, machine, product)
    assert linked.status_code == 201, linked.data
    return space, manager, machine, product, linked.data["id"]


def test_machine_manager_logging_use_debits_available_stock_through_the_ledger():
    space, _manager, machine, product, row_id = _linked("cons-log")
    operator = make_machine_manager("cons-log-mm", space)

    response = _log(operator, machine, row_id, 2)

    assert response.status_code == 200, response.data
    assert response.data["available"] == 4
    current = assert_invariant(product)
    assert (current["total_quantity"], current["available_quantity"]) == (4, 4)
    ledger = InventoryAdjustment.objects.get(product=product)
    assert (ledger.delta_available, ledger.created_by_id) == (-2, operator.pk)
    assert "Consumed by machine" in ledger.reason
    assert AuditLog.objects.filter(action="machine.consumption_logged", actor=operator).exists()
    assert AuditLog.objects.filter(action="inventory.quantity_adjusted", actor=operator,
                                   target_id=str(product.pk)).exists()


@pytest.mark.parametrize("quantity", [7, "1.5", 0, -1])
def test_logging_more_than_available_or_a_non_whole_count_changes_nothing(quantity):
    space, manager, machine, product, row_id = _linked(f"cons-bad-{str(quantity).replace('.', '-')}")
    before = state(product)

    response = _log(manager, machine, row_id, quantity)

    assert response.status_code == 400, response.data
    assert state(product) == before
    assert not InventoryAdjustment.objects.filter(product=product).exists()


def test_logging_use_never_spends_stock_reserved_for_an_accepted_request():
    space, manager, machine, product, row_id = _linked("cons-reserved")
    request, item = pending_request(space, product, 4)
    assert accept(manager, request, item, 4).status_code == 200
    before = state(product)

    assert _log(manager, machine, row_id, 3).status_code == 400
    assert state(product) == before
    assert _log(manager, machine, row_id, 2).status_code == 200
    current = assert_invariant(product)
    assert (current["available_quantity"], current["reserved_quantity"], current["total_quantity"]) == (0, 4, 4)


def test_archiving_or_converting_the_item_stops_logging_until_it_is_restored():
    space, manager, machine, product, row_id = _linked("cons-stale")
    client = authenticated_client(manager)
    consumables = f"{API}/machines/{machine.pk}/consumables"

    assert client.get(consumables).data[0]["available"] == 6

    assert patch_product(manager, product, {"is_archived": True}).status_code == 200
    assert client.get(consumables).data[0]["available"] is None
    before = state(product)
    archived = _log(manager, machine, row_id, 1)
    assert archived.status_code == 400 and "archived" in str(archived.data)
    assert state(product) == before
    assert patch_product(manager, product, {"is_archived": False}).status_code == 200

    assert convert_to_units(manager, product).status_code == 200
    assert client.get(consumables).data[0]["available"] is None
    before = state(product)
    converted = _log(manager, machine, row_id, 1)
    assert converted.status_code == 400 and "quantity-tracked" in str(converted.data)
    assert state(product) == before
    assert_invariant(product)

    assert convert_to_quantity(manager, product).status_code == 200
    assert client.get(consumables).data[0]["available"] == 6
    assert _log(manager, machine, row_id, 1).status_code == 200
    assert assert_invariant(product)["total_quantity"] == 5


def test_only_quantity_items_that_are_not_archived_can_be_linked():
    space = make_space("cons-link")
    manager = make_member("cons-link-sm", space)
    machine = _machine(space)
    archived = quantity_product(space, name="Old bits", total=2, is_archived=True)
    tools = unit_product(space, count=1, name="Spindle")

    assert _link(manager, machine, archived).status_code == 400
    assert _link(manager, machine, tools).status_code == 400
    assert not MachineConsumable.objects.filter(machine=machine).exists()


@pytest.mark.parametrize("kind", ["member", "handout", "other_space_manager", "restricted_manager"])
def test_roles_without_machine_authority_cannot_log_use(kind):
    space, _manager, machine, product, row_id = _linked(f"cons-deny-{kind.replace('_', '-')}")
    user = make_role_user(kind, space)
    before = state(product)

    response = _log(user, machine, row_id, 1)

    assert response.status_code in (403, 404), response.data
    assert state(product) == before
    assert not InventoryAdjustment.objects.filter(product=product).exists()

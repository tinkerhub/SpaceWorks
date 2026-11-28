"""A role linked to ONE machine runs every setting of that machine, and nothing wider.

Owner decision: per-machine staff get all of their machine's settings -- details, status,
public listing, usage and error logs, machine-level consumable links, operators,
maintenance, warranty, machine-specific stock, manual usage, and that machine's service
queue -- through the same endpoints as everyone else. Three directions are asserted per
surface: allowed on the linked machine, refused on ANOTHER machine of the same type (the
link is to a machine, not its type), and refused on the type-wide settings (new machines of
the type, type-wide stock, type pricing and type configuration).
"""

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.makerspaces.models import MakerspaceMembership
from apps.machines.models import Machine, MachineConsumablePool, MachineType
from tests.machines.test_machine_scope_authorization import _manager
from tests.machines.test_machine_scope_surfaces import client_for
from tests.return_helpers import make_member, make_space

pytestmark = pytest.mark.django_db

DENIED = {403, 404}


@pytest.fixture
def shop():
    space = make_space("single-machine-shop")
    press_type = MachineType.objects.create(
        makerspace=space, slug="shop-press", name="Press",
        capability_config={"metering_unit": "count", "requires_booking": False, "uses_consumables": True},
    )
    mine = Machine.objects.create(makerspace=space, machine_type=press_type, name="Press A")
    other = Machine.objects.create(makerspace=space, machine_type=press_type, name="Press B")
    staff = _manager(space, "press-a-staff", machine=mine)
    member = make_member(
        "press-shop-member", space,
        membership_role=MakerspaceMembership.Role.CUSTOM, role="requester",
    )
    return {"space": space, "type": press_type, "mine": mine, "other": other,
            "client": client_for(staff), "member": member}


def _per_machine_calls(shop, machine):
    """(label, method, url, payload, success codes) for every per-machine setting."""
    space, today = shop["space"], timezone.localdate().isoformat()
    return [
        ("details", "patch", reverse("admin-machine-detail", args=[machine.pk]), {"location": "Bay 2"}, {200}),
        ("status", "post", reverse("admin-machine-set-status", args=[machine.pk]), {"status": "maintenance"}, {200}),
        ("public listing", "patch", reverse("admin-machine-publicity", args=[machine.pk]), {"is_public": True}, {200}),
        ("usage log", "post", reverse("admin-machine-usage", args=[machine.pk]), {"hours": "1.50"}, {200, 201}),
        ("error log", "post", reverse("admin-machine-error-logs", args=[machine.pk]),
         {"severity": "warning", "message": "Jam"}, {200, 201}),
        ("consumable link", "post", reverse("admin-machine-consumables", args=[machine.pk]),
         {"measurement": "grams", "label": "Grease", "remaining": "40"}, {200, 201}),
        ("operator", "post", reverse("admin-machine-operators", args=[machine.pk]),
         {"user_id": shop["member"].pk, "access_level": "operate"}, {200, 201}),
        ("maintenance schedule", "post",
         reverse("admin-maintenance-schedule-list-create", args=[space.pk, machine.pk]),
         {"description": "Oil", "interval_days": 30, "next_due": today}, {201}),
        ("warranty", "put", reverse("admin-machine-warranty", args=[machine.pk]), {"vendor_name": "Acme"}, {200}),
        ("machine stock", "post", reverse("admin-machine-service-printer-pools", args=[space.pk]),
         {"machine_id": machine.pk, "material": "Sheet", "quantity": "10"}, {201}),
        ("manual usage", "post", reverse("admin-machine-service-printer-typed-manual-usage", args=[space.pk]),
         {"machine_id": machine.pk, "duration_minutes": 5, "outcome": "success", "quantity": "1"}, {201}),
        ("service request", "post", reverse("admin-machine-service-request-list-create", args=[space.pk]),
         {"requester_id": shop["member"].pk, "machine_id": machine.pk, "title": "Press it"}, {201}),
    ]


@pytest.mark.parametrize("index", range(12))
def test_every_per_machine_setting_works_on_the_linked_machine(shop, index):
    label, method, url, payload, ok = _per_machine_calls(shop, shop["mine"])[index]
    response = getattr(shop["client"], method)(url, payload, format="json")
    assert response.status_code in ok, f"{label}: {response.status_code} {getattr(response, 'data', '')}"


@pytest.mark.parametrize("index", range(12))
def test_the_same_setting_is_refused_on_another_machine_of_the_same_type(shop, index):
    label, method, url, payload, _ = _per_machine_calls(shop, shop["other"])[index]
    response = getattr(shop["client"], method)(url, payload, format="json")
    assert response.status_code != 405, f"{label} does not accept {method.upper()}"
    assert response.status_code in DENIED, f"{label} reached a machine outside the link"
    shop["other"].refresh_from_db()
    assert (shop["other"].status, shop["other"].is_public, shop["other"].location) == (
        Machine.Status.IDLE, False, "",
    )


def test_lifecycle_and_service_queue_work_on_the_linked_machine(shop):
    client, mine = shop["client"], shop["mine"]
    created = client.post(
        reverse("admin-machine-service-request-list-create", args=[shop["space"].pk]),
        {"requester_id": shop["member"].pk, "machine_id": mine.pk, "title": "Queue me"}, format="json",
    )
    assert created.status_code == 201, created.data
    accepted = client.post(
        reverse("admin-machine-service-request-accept", args=[created.data["id"]]), {}, format="json",
    )
    assert accepted.status_code == 200, accepted.data
    other_client = client_for(_manager(shop["space"], "press-b-staff", machine=shop["other"]))
    assert other_client.post(
        reverse("admin-machine-service-request-accept", args=[created.data["id"]]), {}, format="json",
    ).status_code in DENIED
    # Last: unretiring leaves the machine out of service until staff set it idle again.
    assert client.post(reverse("admin-machine-retire", args=[mine.pk]), {}, format="json").status_code == 200
    assert client.post(reverse("admin-machine-unretire", args=[mine.pk]), {}, format="json").status_code == 200


def test_type_wide_settings_stay_with_whole_type_authority(shop):
    client, space, press_type = shop["client"], shop["space"], shop["type"]
    type_pool = MachineConsumablePool.objects.create(
        makerspace=space, machine_type=press_type, material="Shared", unit="count",
        initial_grams="10", remaining_grams="10",
    )
    refused = {
        "new machine of the type": client.post(
            reverse("admin-machines", args=[space.pk]),
            {"name": "Press C", "machine_type_id": press_type.pk}, format="json"),
        "type-wide stock create": client.post(
            reverse("admin-machine-service-printer-pools", args=[space.pk]),
            {"machine_type_id": press_type.pk, "material": "More", "quantity": "1"}, format="json"),
        "type-wide stock adjust": client.post(
            reverse("admin-machine-service-printer-pool-adjustments", args=[type_pool.pk]),
            {"quantity_delta": "1", "reason": "Count"}, format="json"),
        "type-wide stock publish": client.patch(
            reverse("admin-machine-service-printer-pool-detail", args=[type_pool.pk]),
            {"is_public": False}, format="json"),
        "type pricing": client.put(
            reverse("admin-machine-type-pricing-detail", args=[space.pk, press_type.pk]),
            {"rate_per_unit": "1.00", "flat_fee": "0.00", "payment_enabled": False}, format="json"),
        "type settings": client.put(
            reverse("admin-machine-type-settings", args=[space.pk, press_type.pk]),
            {"requires_booking": True}, format="json"),
        "type details": client.patch(
            reverse("admin-machine-type-detail", args=[space.pk, press_type.pk]),
            {"name": "Renamed"}, format="json"),
    }
    for label, response in refused.items():
        assert response.status_code in DENIED, f"{label}: {response.status_code}"
    type_pool.refresh_from_db()
    assert (type_pool.remaining_grams, type_pool.is_public) == (10, True)
    assert Machine.objects.filter(machine_type=press_type).count() == 2
    press_type.refresh_from_db()
    assert press_type.name == "Press"


def test_the_type_list_reports_both_type_wide_capabilities_as_false(shop):
    rows = shop["client"].get(reverse("admin-machine-types", args=[shop["space"].pk])).data
    row = {item["id"]: item for item in rows}[shop["type"].pk]
    assert (row["can_create_machine"], row["can_manage_type_pools"]) == (False, False)
    listed = shop["client"].get(reverse("admin-machines", args=[shop["space"].pk])).json()["results"]
    assert {item["id"]: item["can_edit"] for item in listed} == {shop["mine"].pk: True}

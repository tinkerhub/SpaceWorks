"""TinkerSpace Kochi's machine side, end to end through the HTTP API on the live profile.

The Space Manager registers a machine type and a machine and links the seeded Machine
Manager role to the new type (machine scoping fails closed); the Machine Manager then
logs consumable use against inventory and runs a public service request from accept to
collect. No payment may be raised: `payments` is off on the live site.

On the `checked_in` policy a public machine job is submitted exactly like a borrow
request: the roster identity (mid + typed name) is the requester, signed in or not, and a
body without one is refused before anything is written.
"""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.checkin.models import CheckinIdentity
from apps.machines.models import MachineServiceRequest
from apps.payments.models import Payment
from apps.presence.models import PresenceSession
from tests.deployment_profiles.tinkerspace import (
    MID,
    check,
    register_machine,
    roster,
    rows,
    run_job,
    scope_machine_manager_to,
    staff,
)
from tests.inventory_edit_flows.helpers import API, quantity_product
from tests.return_helpers import authenticated_client

pytestmark = pytest.mark.django_db


def test_machine_registry_consumables_and_checked_in_job_flow(tinkerspace):
    space = tinkerspace
    manager = staff(space, "space_manager")
    operator = staff(space, "machine_manager")
    type_id, machine_id = register_machine(space, manager)
    scope_machine_manager_to(space, manager, type_id)

    ops = authenticated_client(operator)
    listed = ops.get(reverse("admin-machines", kwargs={"makerspace_id": space.pk}))
    assert listed.status_code == 200, listed.data
    assert machine_id in {row["id"] for row in rows(listed)}
    me = ops.get("/api/v1/auth/me")
    assert me.status_code == 200, me.data
    entry = next(row for row in me.data["makerspaces"] if row["id"] == space.pk)
    # `can_see_machines` is newer than main; when present it must open the Machines tab.
    assert entry.get("can_see_machines", True) is True

    # Consumables: the Space Manager links stock, the Machine Manager logs use of it.
    thread = quantity_product(space, name="Embroidery thread", total=6)
    linked = authenticated_client(manager).post(
        f"{API}/machines/{machine_id}/consumables", {"measurement": "count", "product_id": thread.pk},
        format="json",
    )
    assert linked.status_code == 201, linked.data
    logged = ops.post(f"{API}/machines/{machine_id}/consumables/{linked.data['id']}/log",
                      {"quantity": "2"}, format="json")
    assert logged.status_code == 200, logged.data
    check(thread, total=4, available=4)

    # A public service request: refused without a roster identity, accepted with one.
    submit_url = f"/api/v1/public/{space.slug}/machine-service-requests"
    body = {"machine_id": machine_id, "title": "Club stickers"}
    with roster() as fetch:
        bare = APIClient().post(submit_url, body, format="json")
        assert bare.status_code == 400, bare.data
        assert not MachineServiceRequest.objects.exists()
        fetch.assert_not_called()
        submitted = APIClient().post(submit_url, {**body, "checkin_mid": MID, "name": "asha menon"},
                                     format="json")
    assert submitted.status_code == 201, submitted.data
    job = MachineServiceRequest.objects.get(public_token=submitted.data["public_token"])
    identity = CheckinIdentity.objects.get(makerspace=space)
    assert job.status == MachineServiceRequest.Status.PENDING
    assert (job.requester_id, job.requester_name) == (identity.user_id, "Asha Menon")

    # The Machine Manager runs it through to collection. A check-in walk-in settles at
    # the counter, but with `payments` off no charge row may be raised at all.
    run_job(operator, job, machine_id)
    job.refresh_from_db()
    assert job.status == MachineServiceRequest.Status.COLLECTED
    assert not Payment.objects.filter(makerspace=space).exists()
    assert not PresenceSession.objects.exists()


def test_machine_dashboard_for_the_machine_manager_is_machine_scoped(tinkerspace):
    space = tinkerspace
    operator = staff(space, "machine_manager")

    dashboard = authenticated_client(operator).get(f"{API}/makerspace/{space.pk}/dashboard")

    assert dashboard.status_code == 200, dashboard.data
    assert dashboard.data["scope_mode"] == "machine"
    assert "pending_payments" not in dashboard.data

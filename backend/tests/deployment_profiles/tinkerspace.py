"""The TinkerSpace KOCHI live deployment profile, built through the real module services.

TinkerSpace self-hosts SpaceWorks from `origin/main` (the 0.9.0 series) on EC2, installed
with `setup.sh` option 4 and kept current by the runner-driven `update.sh
--no-module-changes` (docs/deploy-ec2.md). That path fixes the module set:

* `apply_profile(..., "checkin")` -- core + the workshop extras + the inventory lifecycle
  (`module_profiles._CHECKIN_EXTRAS`);
* plus the keys option 4 forces on (`scripts/request-access-selection.sh`
  `MODULE_FORCE_ON`, docs/deploy-ec2.md "Enabling the modules and Telegram");
* `membership` off, and with it `events` and `bookings` (both require it), `payments`,
  `member_accounts` and `mobile` -- none is in either list.

Public requests run on the CHECK-IN gate (`public_request_mode = checked_in`, bound to
upstream space 1, roster URL from the deployment's `CHECKIN_API_URL`), read off the live
server's `tinkerspace-kochi` row. Borrowers are matched against the upstream roster; there
is no account-less contact form. Updates never touch modules, so this is the set the next
release will meet. If the owner changes the live set, change `FORCED_ON`/`EXPECTED_MODULES`
here and nowhere else. `tinkerspace_calicut.py` is the sibling account-required space.
"""

import itertools
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.checkin.client import CheckinEntry
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.makerspaces.module_install import apply_profile, install_module
from apps.makerspaces.module_profiles import CHECKIN
from apps.makerspaces.request_access import CHECKED_IN, MODE_CHECKED_IN, set_request_access
from tests.handout_roles import make_handout_member
from tests.inventory_edit_flows.helpers import assert_invariant
from tests.return_helpers import authenticated_client, make_user

FORCED_ON = (
    "reports", "telegram", "guest_handover", "machines", "machine_service", "printing",
    "maintenance", "procurement",
)

CORE = frozenset({
    "public_inventory", "request_workflow", "staff_admin", "scanner", "evidence_uploads",
    "qr_management",
})
EXPECTED_MODULES = CORE | frozenset({
    # `checkin` profile: workshop extras...
    "machines", "machine_service", "printing", "maintenance", "reports", "notifications",
    "email",
    # ...plus the inventory lifecycle...
    "guest_handover", "bulk_import", "containers", "stock_transfers", "stocktake",
    "qr_print_batches", "asset_units",
    # ...plus what setup option 4 forces on that the profile does not already carry.
    "telegram", "procurement",
})

# Off on the live site. Nothing in the flows below may need any of them.
OFF_MODULES = frozenset({
    "events", "bookings", "membership", "payments", "member_accounts", "mobile",
})

# Mirror of `frontend/src/features/staff/staffTabs.ts` TAB_MODULES for the console tabs
# that belong to the switched-off programme: a tab renders only when its module is in
# the makerspace row's `enabled_modules`. Keep in step with that file.
OFF_PROGRAMME_TABS = {
    "events": "events",
    "bookings": "bookings",
    "members": "membership",
    "payments": "payments",
}

# The live binding: upstream check-in space 1. The URL is a stand-in for the
# deployment's CHECKIN_API_URL (set by the conftest); the roster itself is always faked.
CHECKIN_SPACE_ID = 1
ROSTER_URL = "https://checkin.example.test/api/roster"
MID = 4431


def make_operator(slug):
    return make_user(
        f"{slug}-operator", role=User.Role.SUPERADMIN, is_staff=True, is_superuser=True,
        access_status=User.AccessStatus.ACTIVE,
    )


def build_tinkerspace(slug="tinkerspace-kochi"):
    operator = make_operator(slug)
    space = Makerspace.objects.create(
        name="TinkerSpace Kochi", slug=slug, public_inventory_enabled=True,
        checkin_space_id=CHECKIN_SPACE_ID,
    )
    apply_profile(space, CHECKIN, actor=operator)
    for key in FORCED_ON:
        install_module(space, key, actor=operator)
    assert set_request_access(space, MODE_CHECKED_IN, actor=operator) == CHECKED_IN
    space.refresh_from_db()
    assert set(space.enabled_modules) == EXPECTED_MODULES, sorted(space.enabled_modules)
    return space


# --- people ------------------------------------------------------------------------

def staff(space, role_slug, username=None):
    """A staffer on one of the seeded roles, shaped like `attach_staff_membership` writes."""
    role = MakerspaceRole.objects.get(makerspace=space, slug=role_slug)
    legacy = role.legacy_role or MakerspaceMembership.Role.CUSTOM
    user = make_user(
        username or f"{role_slug}-{space.slug}",
        role=User.Role.SPACE_MANAGER if legacy == "space_manager" else User.Role.REQUESTER,
        access_status=User.AccessStatus.ACTIVE,
    )
    MakerspaceMembership.objects.create(user=user, makerspace=space, role=legacy, assigned_role=role)
    return user


@dataclass(frozen=True)
class Crew:
    space_manager: User
    inventory_manager: User
    machine_manager: User
    desk: User  # the front-desk custom role holding the handout actions


def crew(space):
    return Crew(
        space_manager=staff(space, "space_manager"),
        inventory_manager=staff(space, "inventory_manager"),
        machine_manager=staff(space, "machine_manager"),
        desk=make_handout_member(f"desk-{space.slug}", space),
    )


def walk_in_borrower(space):
    """An active account with the plain Member role and NO presence session."""
    user = make_user(
        f"walk-in-{uuid.uuid4().hex[:10]}", access_status=User.AccessStatus.ACTIVE,
        phone="+919847012345", display_name="Walk In",
    )
    MakerspaceMembership.objects.create(
        user=user, makerspace=space, role=MakerspaceMembership.Role.CUSTOM,
        assigned_role=MakerspaceRole.objects.get(makerspace=space, slug="member"),
    )
    return user


# --- the upstream roster (faked exactly as tests/checkin/ does) ----------------------

def roster_entry(mid=MID, name="Asha Menon", project="Line follower",
                 purpose="Working on a project", space_id=CHECKIN_SPACE_ID):
    now = datetime.now(timezone.utc)
    return CheckinEntry(
        mid=mid, name=name, avatar="", purpose=purpose, project_name=project,
        check_in_time=now - timedelta(hours=1), check_out_time=now + timedelta(hours=2),
        space_id=space_id,
    )


@contextmanager
def roster(*entries):
    """Serve `entries` (default: Asha, checked in on a project) as the live roster."""
    entries = entries or (roster_entry(),)
    with patch("apps.checkin.client.fetch_roster", return_value=list(entries)) as fetch:
        yield fetch


# The public submit and lookup carry per-IP budgets (2/min, 5/min) charged before the
# handler runs; each call gets its own documentation-range address so a test that posts
# several times measures the gate, not the throttle.
_ADDRESSES = itertools.count()


def _ip(ip):
    return ip or f"203.0.113.{next(_ADDRESSES) % 250 + 1}"


def checkin_lookup(space, name, *, ip=None):
    """Step 1 of the public borrow form: find yourself on the roster by name."""
    return APIClient().post(
        reverse("checkin:lookup", args=[space.slug]), {"name": name}, format="json", REMOTE_ADDR=_ip(ip),
    )


def submit_checked_in(space, lines, *, mid=MID, name="Asha Menon", ip=None):
    """Step 2: the borrow request carrying the confirmed mid and the typed name."""
    return APIClient().post(
        reverse("hardware_requests:request-submit", args=[space.slug]),
        {
            "checkin_mid": mid,
            "name": name,
            "requested_for": "Line follower build",
            "items": [{"product_id": product.pk, "quantity": quantity} for product, quantity in lines],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
        REMOTE_ADDR=_ip(ip),
    )


def submit_anonymous(space, lines, *, ip=None, name="Asha Menon",
                     email="Asha@Example.Test"):
    """What an ACCOUNT-LESS (`anyone`) borrow form sends: contact details, no account."""
    return APIClient().post(
        reverse("hardware_requests:request-submit", args=[space.slug]),
        {
            "contact_name": name,
            "contact_email": email,
            "contact_phone": "+91 98470 12345",
            "requested_for": "Line follower build",
            "items": [{"product_id": product.pk, "quantity": quantity} for product, quantity in lines],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
        REMOTE_ADDR=_ip(ip),
    )


def lookup(token):
    return APIClient().get(reverse("hardware_requests:request-status", args=[token]))


def check(product, **expected):
    """`assert_invariant`, then the named buckets (``available=3`` -> available_quantity)."""
    current = assert_invariant(product)
    for field, value in expected.items():
        assert current[f"{field}_quantity"] == value, (field, current)
    return current


# --- machines (shared by both TinkerSpace profiles) -----------------------------------

def rows(response):
    data = response.data
    return data["results"] if isinstance(data, dict) and "results" in data else data


def register_machine(space, manager):
    """Register equipment and explicitly publish it for public service intake."""
    client = authenticated_client(manager)
    kind = client.post(
        reverse("admin-machine-types", kwargs={"makerspace_id": space.pk}),
        {"slug": "embroidery", "name": "Embroidery machine",
         "capability_config": {"metering_unit": "count", "requires_booking": False}},
        format="json",
    )
    assert kind.status_code == 201, kind.data
    machine = client.post(
        reverse("admin-machines", kwargs={"makerspace_id": space.pk}),
        {"machine_type_id": kind.data["id"], "name": "Brother PE800", "location": "Fab bay",
         "notes": "Club badges and patches"},
        format="json",
    )
    assert machine.status_code == 201, machine.data
    machine_id = machine.data["id"]
    published = client.patch(
        reverse("admin-machine-publicity", args=[machine_id]), {"is_public": True}, format="json",
    )
    assert published.status_code == 200, published.data
    return kind.data["id"], machine_id


def scope_machine_manager_to(space, manager, type_id):
    """What Settings -> Roles -> Machine Manager -> machine scope does in the console."""
    role = MakerspaceRole.objects.get(makerspace=space, slug="machine_manager")
    url = reverse("admin-role-machine-scope", args=[space.pk, role.pk])
    client = authenticated_client(manager)
    current = client.get(url)
    assert current.status_code == 200, current.data
    saved = client.put(url, {
        "machine_type_ids": sorted({*current.data["machine_type_ids"], type_id}),
        "machine_ids": list(current.data["machine_ids"]),
    }, format="json")
    assert saved.status_code == 200, saved.data
    assert type_id in saved.data["machine_type_ids"]


def run_job(operator, job, machine_id):
    """The Machine Manager runs a service job from accept to collection."""
    client = authenticated_client(operator)
    for action, payload in (("accept", {"estimated_minutes": 30}), ("start", {"machine_id": machine_id}),
                            ("complete", {"actual_minutes": 25}), ("collect", {})):
        response = client.post(f"/api/v1/admin/machine-service/requests/{job.pk}/{action}", payload,
                               format="json")
        assert response.status_code == 200, (action, response.data)

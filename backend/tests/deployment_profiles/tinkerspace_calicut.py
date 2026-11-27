"""The TinkerSpace CALICUT live deployment profile -- the account-required sibling of Kochi.

Same server, same install path (`setup.sh` option 4, `update.sh --no-module-changes`), so
the same base set as `tinkerspace.py`, read off the live `tinkerspace-calicut` row:

* Kochi's 22 modules MINUS `maintenance` PLUS `payments` (23 keys);
* `public_request_mode = disabled` with no upstream check-in binding -- borrowing needs a
  signed-in account (the derived `accounts` policy: membership is off, so any active
  account may ask and staff acceptance is the control);
* still no `membership`, so no `events`, `bookings`, `member_accounts` or `mobile`.

`payments` is on but nothing online is configured, so a priced machine job raises a
counter-settlement charge that staff reconcile; there is no booking or event that could
ever owe a refund. If the owner changes the live set, change `CALICUT_MODULES` here.
"""

import uuid

from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.makerspaces.module_install import apply_profile, install_module, uninstall_module
from apps.makerspaces.module_profiles import CHECKIN
from apps.makerspaces.request_access import ACCOUNTS, MODE_DISABLED, effective_policy
from tests.deployment_profiles.tinkerspace import EXPECTED_MODULES, FORCED_ON, make_operator
from tests.return_helpers import authenticated_client, make_user

CALICUT_MODULES = (EXPECTED_MODULES - {"maintenance"}) | {"payments"}

# Off on the live Calicut site; nothing in its flows may need any of them.
CALICUT_OFF = frozenset({"events", "bookings", "membership", "member_accounts", "mobile", "maintenance"})


def build_calicut(slug="tinkerspace-calicut"):
    operator = make_operator(slug)
    space = Makerspace.objects.create(name="TinkerSpace Calicut", slug=slug, public_inventory_enabled=True)
    apply_profile(space, CHECKIN, actor=operator)
    for key in (*FORCED_ON, "payments"):
        install_module(space, key, actor=operator)
    uninstall_module(space, "maintenance", actor=operator)
    space.refresh_from_db()
    assert set(space.enabled_modules) == CALICUT_MODULES, sorted(space.enabled_modules)
    assert (space.public_request_mode, space.checkin_space_id) == (MODE_DISABLED, None)
    assert effective_policy(space) == ACCOUNTS
    return space


def signed_in_member(space, username=None):
    """An active account on the plain Member role -- what borrows from Calicut."""
    user = make_user(
        username or f"member-{uuid.uuid4().hex[:10]}", access_status=User.AccessStatus.ACTIVE,
        display_name="Ravi Maker", phone="+919847000000",
    )
    MakerspaceMembership.objects.create(
        user=user, makerspace=space, role=MakerspaceMembership.Role.CUSTOM,
        assigned_role=MakerspaceRole.objects.get(makerspace=space, slug="member"),
    )
    return user


def submit_as(user, space, lines):
    """The public borrow form, signed in: no contact fields, no roster -- the account."""
    client = authenticated_client(user) if user is not None else APIClient()
    return client.post(
        reverse("hardware_requests:request-submit", args=[space.slug]),
        {"requested_for": "Robot arm", "items": [{"product_id": p.pk, "quantity": q} for p, q in lines]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
    )


def payments_url(space, payment=None, action=None):
    base = reverse("payment-reconciliation-list", args=[space.pk])
    return base if payment is None else f"{base}/{payment.pk}/{action}"

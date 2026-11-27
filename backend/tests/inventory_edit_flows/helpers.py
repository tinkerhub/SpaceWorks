"""Builders, API calls and the bucket invariant shared by the inventory edit-flow suite.

Everything here drives the real HTTP endpoints; only fixtures (users, products, a
pending request, evidence rows) are written to the database directly.
"""

import uuid
from collections import Counter

from apps.accounts.models import User
from apps.boxes.models import QrCode
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole
from apps.presence import services as presence
from tests.handout_roles import make_handout_member
from tests.return_helpers import (
    authenticated_client,
    make_issue_evidence,
    make_member,
    make_product,
    make_return_evidence,
    make_space,
    make_user,
)

BUCKETS = (
    "available_quantity",
    "reserved_quantity",
    "issued_quantity",
    "damaged_quantity",
    "lost_quantity",
    "needs_fix_quantity",
)
COUNT_FIELDS = ("total_quantity", *BUCKETS)
API = "/api/v1/admin"

ALLOWED_EDITORS = ("superadmin", "space_manager", "inventory_manager")
REFUSED_EDITORS = (
    "machine_manager",
    "member",
    "handout",
    "restricted_manager",
    "suspended_manager",
    "other_space_manager",
)


# --- invariant ---------------------------------------------------------------------

def counts(product):
    product.refresh_from_db()
    return {field: getattr(product, field) for field in COUNT_FIELDS}


def assert_invariant(product):
    """total == sum of buckets, nothing negative, and unit rows back individual counts."""
    current = counts(product)
    assert all(value >= 0 for value in current.values()), current
    assert current["total_quantity"] == sum(current[field] for field in BUCKETS), current
    if product.tracking_mode == TrackingMode.INDIVIDUAL:
        live = InventoryAsset.objects.filter(product_id=product.pk).exclude(
            status=InventoryAsset.Status.RETIRED
        )
        status = Counter(live.values_list("status", flat=True))
        S = InventoryAsset.Status
        assert current["total_quantity"] == live.count(), (current, status)
        assert current["issued_quantity"] == status[S.ISSUED], (current, status)
        assert current["damaged_quantity"] == status[S.DAMAGED], (current, status)
        assert current["lost_quantity"] == status[S.LOST], (current, status)
        assert current["needs_fix_quantity"] == status[S.MAINTENANCE], (current, status)
        # Accepted-but-unissued units stay AVAILABLE rows while the product counts them reserved.
        assert (
            current["available_quantity"] + current["reserved_quantity"]
            == status[S.AVAILABLE] + status[S.RESERVED]
        ), (current, status)
    return current


def state(product):
    """Everything an edit could change on a product, for refused-edit comparisons."""
    row = InventoryProduct.objects.filter(pk=product.pk).values(
        *COUNT_FIELDS, "name", "description", "storage_location", "is_archived", "tracking_mode",
    ).get()
    units = list(
        InventoryAsset.objects.filter(product_id=product.pk)
        .order_by("pk")
        .values_list("pk", "status", "notes", "box_id")
    )
    return row, units


# --- people ------------------------------------------------------------------------

def make_superadmin(username):
    return make_user(username, role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE)


def make_inventory_manager(username, space):
    return make_member(
        username, space,
        membership_role=MakerspaceMembership.Role.INVENTORY_MANAGER, role=User.Role.REQUESTER,
    )


def make_machine_manager(username, space):
    return make_member(
        username, space,
        membership_role=MakerspaceMembership.Role.MACHINE_MANAGER, role=User.Role.REQUESTER,
    )


def make_plain_member(username, space, *, present=False, **extra):
    user = make_user(username, access_status=User.AccessStatus.ACTIVE, **extra)
    MakerspaceMembership.objects.create(
        user=user,
        makerspace=space,
        role=MakerspaceMembership.Role.CUSTOM,
        assigned_role=MakerspaceRole.objects.get(makerspace=space, slug="member"),
    )
    if present:
        presence.start_session(user, space, 60)
    return user


def make_role_user(kind, space):
    """One user per role kind the edit matrix exercises."""
    name = f"{kind}-{space.slug}"
    if kind == "superadmin":
        return make_superadmin(name)
    if kind == "space_manager":
        return make_member(name, space)
    if kind == "inventory_manager":
        return make_inventory_manager(name, space)
    if kind == "machine_manager":
        return make_machine_manager(name, space)
    if kind == "member":
        return make_plain_member(name, space)
    if kind == "handout":
        return make_handout_member(name, space)
    if kind in ("restricted_manager", "suspended_manager"):
        user = make_member(name, space)
        user.access_status = (
            User.AccessStatus.RESTRICTED if kind == "restricted_manager" else User.AccessStatus.SUSPENDED
        )
        user.save(update_fields=["access_status"])
        return user
    if kind == "other_space_manager":
        return make_member(name, make_space(f"{space.slug}-other"))
    raise AssertionError(f"unknown role kind {kind}")


def borrower(space):
    """A fresh eligible, checked-in member a direct handout can be given to."""
    return make_plain_member(
        f"borrower-{uuid.uuid4().hex[:10]}", space, present=True,
        phone="+15550101010", display_name="Bench Borrower",
    )


# --- inventory ---------------------------------------------------------------------

def quantity_product(space, name="Bench PSU", total=5, **overrides):
    return make_product(space, name=name, total_quantity=total, available_quantity=total, **overrides)


def unit_product(space, count=2, name="Cordless Drill", *, with_qr=True):
    """An individual item with `count` available unit rows (and, by default, unit QRs)."""
    product = make_product(
        space, name=name, tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=count, available_quantity=count,
    )
    for index in range(count):
        asset = InventoryAsset.objects.create(
            makerspace=space, product=product, asset_tag=f"{product.pk}-U{index + 1}",
        )
        if with_qr:
            QrCode.objects.create(makerspace=space, target_type=QrCode.TargetType.ASSET, target_id=asset.pk)
    return product


def units(product, status=None):
    queryset = InventoryAsset.objects.filter(product_id=product.pk).order_by("pk")
    return list(queryset.filter(status=status) if status else queryset)


def unit_qr(asset):
    return QrCode.objects.get(
        target_type=QrCode.TargetType.ASSET, target_id=asset.pk, status=QrCode.Status.ACTIVE,
    )


# --- inventory endpoints -----------------------------------------------------------

def patch_product(user, product, body):
    return authenticated_client(user).patch(f"{API}/inventory/{product.pk}", body, format="json")


def adjust(user, product, reason="Stock count correction", **deltas):
    return authenticated_client(user).post(
        f"{API}/inventory/{product.pk}/adjust-quantity", {**deltas, "reason": reason}, format="json",
    )


def set_available(user, product, target):
    """What the console's "Set available" mode sends: one delta from the current count."""
    product.refresh_from_db()
    return adjust(user, product, reason="Set available", delta_available=target - product.available_quantity)


def convert_to_units(user, product):
    return authenticated_client(user).post(f"{API}/inventory/{product.pk}/convert-to-units")


def convert_to_quantity(user, product):
    return authenticated_client(user).post(f"{API}/inventory/{product.pk}/convert-to-quantity")


def generate_units(user, product, count, **extra):
    """QR Tools' generate by default; ``add_units=True`` is the item editor's Add units."""
    return authenticated_client(user).post(
        f"{API}/products/{product.pk}/assets/generate", {"count": count, **extra}, format="json",
    )


def retire_unit(user, asset):
    return authenticated_client(user).post(f"{API}/assets/{asset.pk}/retire")


def unit_fix(user, asset, action):
    return authenticated_client(user).post(f"{API}/assets/{asset.pk}/fix-status", {"action": action}, format="json")


def shelf(user, product, action, quantity):
    return authenticated_client(user).post(
        f"{API}/inventory/{product.pk}/needs-fix", {"action": action, "quantity": quantity}, format="json",
    )


# --- request workflow endpoints ----------------------------------------------------

def pending_request(space, product, quantity):
    requester = make_user(f"requester-{uuid.uuid4().hex[:10]}", access_status=User.AccessStatus.ACTIVE)
    request = HardwareRequest.objects.create(
        makerspace=space, requester=requester, requester_username=requester.username,
        status=HardwareRequest.Status.PENDING_APPROVAL,
    )
    item = HardwareRequestItem.objects.create(request=request, product=product, requested_quantity=quantity)
    return request, item


def accept(user, request, item, quantity):
    return authenticated_client(user).post(
        f"{API}/requests/{request.pk}/accept",
        {"accepted_quantities": [{"item_id": item.pk, "quantity": quantity}]},
        format="json",
    )


def issue(user, request, qr_payloads=()):
    evidence = make_issue_evidence(request.makerspace, user)
    return authenticated_client(user).post(
        f"{API}/requests/{request.pk}/issue",
        {"evidence_id": evidence.pk, "remark": "Handed over at the desk.", "asset_qr_payloads": list(qr_payloads)},
        format="json",
    )


def return_request(user, request, resolutions):
    evidence = make_return_evidence(request.makerspace, user)
    return authenticated_client(user).post(
        f"{API}/requests/{request.pk}/return",
        {"evidence_id": evidence.pk, "remark": "Checked on return.", "resolutions": resolutions},
        format="json",
    )


def direct_loan(user, space, **body):
    payload = {"borrower_id": borrower(space).pk, "evidence_id": make_issue_evidence(space, user).pk, **body}
    return authenticated_client(user).post(f"{API}/makerspace/{space.pk}/direct-loans", payload, format="json")


def direct_return(user, loan, resolutions, **extra):
    evidence = make_return_evidence(loan.makerspace, user)
    return authenticated_client(user).post(
        f"{API}/direct-loans/{loan.pk}/return",
        {"evidence_id": evidence.pk, "notes": "Checked on return.", "resolutions": resolutions, **extra},
        format="json",
    )

"""The live self-hosted profile must behave exactly as before the 2026-11 gap fixes.

That deployment runs public requests in ACCOUNT-LESS ("anyone") mode with `membership`,
`events` and `bookings` uninstalled -- inventory and machines plus core only, with the
default-enabled self-checkout feature. Every change in the membership / check-in /
organization batch must be inert there. These pin the surfaces it actually uses.
"""

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.serializers import user_payload
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole
from apps.makerspaces.request_access import MODE_ANYONE
from tests.return_helpers import make_member, make_product, make_space

pytestmark = pytest.mark.django_db

PROFILE = [
    "public_inventory", "request_workflow", "staff_admin", "scanner", "evidence_uploads",
    "qr_management", "machines", "machine_service",
]


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


def _profile_space(slug):
    space = make_space(slug)
    space.enabled_modules = list(PROFILE)
    space.public_request_mode = MODE_ANYONE
    space.save()
    space.refresh_from_db()
    assert space.public_request_mode == MODE_ANYONE
    assert "inventory.self_checkout" in space.enabled_features
    return space


def _submit(space, body, key):
    return APIClient().post(
        reverse("hardware_requests:request-submit", args=[space.slug]), body, format="json", HTTP_IDEMPOTENCY_KEY=key,
    )


def test_account_less_borrow_submissions_are_unchanged():
    space = _profile_space("profile-borrow")
    product = make_product(space)
    items = [{"product_id": product.id, "quantity": 1}]

    plain = _submit(space, {"contact_name": "Ada", "contact_email": "ada@example.test", "items": items}, "p1")
    stray = _submit(space, {"contact_name": "Bo", "contact_email": "bo@example.test", "contact_phone": "",
                            "requested_for": "Bench", "website": "", "items": items}, "p2")

    assert plain.status_code == 201, plain.content
    assert stray.status_code == 201, stray.content
    assert HardwareRequest.objects.filter(makerspace=space).count() == 2


def test_check_in_lookup_is_still_absent_on_this_policy():
    space = _profile_space("profile-lookup")
    response = APIClient().post(reverse("checkin:lookup", args=[space.slug]), {"name": "Ada"}, format="json")
    assert response.status_code == 404


def test_self_checkout_prerequisites_stay_reachable_with_membership_off():
    # Self-checkout calls require_active_member_presence; its session must still be startable.
    space = _profile_space("profile-presence")
    staff = make_member("profile-presence-staff", space)
    client = APIClient()
    client.force_authenticate(staff)

    started = client.post(f"/api/v1/public/{space.slug}/presence-sessions", {"duration_minutes": 60}, format="json")
    waiver = client.get(reverse("member-waiver", kwargs={"makerspace_id": space.id}))

    assert started.status_code == 201, started.content
    assert waiver.status_code == 200


def test_community_membership_surfaces_stay_off():
    space = _profile_space("profile-membership")
    staff = make_member("profile-membership-staff", space)
    client = APIClient()
    client.force_authenticate(staff)

    join = client.post(f"/api/v1/public/{space.slug}/membership-requests", {}, format="json")
    verify_queue = client.get(reverse("member-verifications", kwargs={"makerspace_id": space.id}))

    assert join.status_code == 400 and "module" in join.data
    assert verify_queue.status_code == 400 and "module" in verify_queue.data


def test_ordinary_staff_get_no_organization_navigation():
    space = _profile_space("profile-staff")
    staff = make_member("profile-staff-manager", space)
    role = MakerspaceRole.objects.get(makerspace=space, slug="space_manager")
    MakerspaceMembership.objects.filter(user=staff).update(assigned_role=role)

    assert user_payload(staff)["organizations"] == []

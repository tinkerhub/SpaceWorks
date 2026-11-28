"""The three public request modes against each other's request shapes.

`request_access` keeps exactly one stored `public_request_mode`, so at most one of the
account-less branches in `RequestSubmitView` is ever live. These tests post each mode's
body shape at every OTHER mode and check that it is refused or ignored -- never quietly
filed under the wrong identity -- and that the upstream roster is touched only on
`checked_in`. They also pin what staff see on the review card for each identity.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.checkin.client import CheckinEntry, CheckinUnavailable
from apps.checkin.models import CheckinIdentity
from apps.checkin.transport import REASON_NOT_CONFIGURED, REASON_TIMEOUT
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.request_access import MODE_ANYONE, MODE_CHECKED_IN, MODE_DISABLED
from tests.return_helpers import make_member, make_product, make_space

pytestmark = pytest.mark.django_db

MODULES = ["public_inventory", "request_workflow", "staff_admin", "scanner",
           "evidence_uploads", "qr_management", "guest_handover", "containers"]


@pytest.fixture(autouse=True)
def _clear_cache():
    # Throttle counters and the lookup roster cache both live in the shared cache.
    cache.clear()
    yield
    cache.clear()


def _space(slug, mode):
    space = make_space(slug)
    space.enabled_modules = list(MODULES)
    space.public_request_mode = mode
    space.checkin_space_id = 1 if mode == MODE_CHECKED_IN else None
    space.save()
    return space


def _entry(mid=443, name="Ada Example", space_id=1):
    now = datetime.now(timezone.utc)
    return CheckinEntry(
        mid=mid, name=name, avatar="", purpose="Working on a project",
        project_name="Metrocard", check_in_time=now - timedelta(hours=1),
        check_out_time=None, space_id=space_id,
    )


def _roster(*entries, **kwargs):
    return patch("apps.checkin.client.fetch_roster", return_value=list(entries), **kwargs)


def _items(product):
    return [{"product_id": product.id, "quantity": 1}]


def _contact_body(product):
    return {"contact_name": "Ada Lovelace", "contact_email": "Ada@Example.Test",
            "requested_for": "Bench work", "items": _items(product)}


def _checkin_body(product):
    return {"checkin_mid": 443, "name": "Ada Example", "requested_for": "Bench work",
            "items": _items(product)}


def _post(space, body, *, key="k1", client=None):
    return (client or APIClient()).post(
        reverse("hardware_requests:request-submit", args=[space.slug]),
        body, format="json", HTTP_IDEMPOTENCY_KEY=key,
    )


def _signed_in(username, **fields):
    user = User.objects.create_user(
        username=username, display_name="Signed In", email=f"{username}@example.test",
        access_status=User.AccessStatus.ACTIVE, **fields,
    )
    client = APIClient()
    client.force_authenticate(user)
    return user, client


# --------------------------------------------------------------- cross-mode shapes


def test_checked_in_refuses_a_contact_shaped_body_without_reading_the_roster():
    space = _space("mx-checkin-contact", MODE_CHECKED_IN)
    product = make_product(space)

    with _roster(_entry()) as fetch:
        nameless = _post(space, _contact_body(product))
        midless = _post(space, {**_contact_body(product), "name": "Ada Example"}, key="k2")

    # A contact-shaped body is the OTHER account-less mode's form (a tab opened before the
    # operator switched modes): a typed 409 the form turns into "Reload", not field errors
    # for fields the visitor was never shown.
    for stale in (nameless, midless):
        assert stale.status_code == 409
        assert stale.json()["code"] == "request_mode_changed"
    fetch.assert_not_called()
    assert not HardwareRequest.objects.filter(makerspace=space).exists()


def test_anyone_mode_never_treats_a_checkin_shaped_body_as_check_in():
    space = _space("mx-anyone-checkin", MODE_ANYONE)
    product = make_product(space)

    with _roster(_entry()) as fetch:
        bare = _post(space, _checkin_body(product))
        mixed = _post(space, {**_checkin_body(product), **_contact_body(product)}, key="k2")

    # The stale check-in form (mid, no contact) is told the mode changed; a body that
    # carries this mode's contact fields is a correct submission, stray mid or not.
    assert bare.status_code == 409
    assert bare.json()["code"] == "request_mode_changed"
    assert mixed.status_code == 201, mixed.content
    fetch.assert_not_called()
    row = HardwareRequest.objects.get(makerspace=space)
    space.refresh_from_db()
    assert row.requester_id == space.anonymous_requester_id
    assert row.checkin_identity is None and row.checkin_verified_at is None
    assert row.requester_name == "Ada Lovelace"
    assert not CheckinIdentity.objects.filter(makerspace=space).exists()


def test_account_mode_refuses_every_signed_out_shape_and_has_no_lookup():
    space = _space("mx-accounts", MODE_DISABLED)
    product = make_product(space)

    with _roster(_entry()) as fetch:
        contact = _post(space, _contact_body(product))
        checkin = _post(space, _checkin_body(product), key="k2")
        lookup = APIClient().post(
            reverse("checkin:lookup", args=[space.slug]), {"name": "Ada Example"}, format="json",
        )

    assert (contact.status_code, checkin.status_code, lookup.status_code) == (401, 401, 404)
    fetch.assert_not_called()
    assert not HardwareRequest.objects.filter(makerspace=space).exists()


def test_a_checked_in_space_without_a_usable_binding_reads_as_account_mode():
    """A stored `checked_in` whose space binding is unusable must fail CLOSED (401),
    never fall open to account-less submission."""
    space = _space("mx-unbound", MODE_CHECKED_IN)
    product = make_product(space)
    # The console and `set_request_access` refuse a non-positive binding, but the
    # database permits it (a restore or raw SQL), which is what effective_policy guards.
    type(space).objects.filter(pk=space.pk).update(checkin_space_id=0)

    with _roster(_entry()) as fetch:
        checkin = _post(space, _checkin_body(product))
        contact = _post(space, _contact_body(product), key="k2")

    assert (checkin.status_code, contact.status_code) == (401, 401)
    fetch.assert_not_called()


@pytest.mark.parametrize(
    "mode, signed_in",
    [(MODE_CHECKED_IN, False), (MODE_CHECKED_IN, True), (MODE_ANYONE, False),
     (MODE_DISABLED, True)],
)
@pytest.mark.parametrize("body", [[], ["items"], "items", 7])
def test_a_non_object_body_is_a_400_on_every_branch(mode, signed_in, body):
    space = _space(f"mx-shape-{mode}-{signed_in}", mode)
    client = _signed_in(f"shape-{mode}")[1] if signed_in else None

    with _roster(_entry()) as fetch:
        response = _post(space, body, client=client)

    assert response.status_code == 400, response.content
    fetch.assert_not_called()


# ----------------------------------------------------------------------- lookup


def test_lookup_outage_is_a_503_never_an_empty_match_list():
    space = _space("mx-lookup-down", MODE_CHECKED_IN)
    outage = CheckinUnavailable("Check-in service is unavailable.", reason=REASON_TIMEOUT)

    with patch("apps.checkin.client.fetch_roster", side_effect=outage):
        response = APIClient().post(
            reverse("checkin:lookup", args=[space.slug]), {"name": "Ada Example"}, format="json",
        )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Check-in service is unavailable.", "code": "checkin_unavailable", "reason": "unavailable",
    }


def test_lookup_on_a_space_without_a_roster_says_so_instead_of_offering_a_retry():
    space = _space("mx-lookup-unset", MODE_CHECKED_IN)
    missing = CheckinUnavailable("no roster URL", reason=REASON_NOT_CONFIGURED)

    with patch("apps.checkin.client.fetch_roster", side_effect=missing):
        response = APIClient().post(
            reverse("checkin:lookup", args=[space.slug]), {"name": "Ada Example"}, format="json",
        )

    assert response.status_code == 503
    assert response.json()["reason"] == "not_configured"
    assert "ask the staff at the desk" in response.json()["detail"]


def test_lookup_discards_a_namesake_checked_in_at_another_space():
    space = _space("mx-lookup-space", MODE_CHECKED_IN)

    with _roster(_entry(mid=7, space_id=2), _entry(mid=8, space_id=1)):
        both = APIClient().post(
            reverse("checkin:lookup", args=[space.slug]), {"name": "Ada Example"}, format="json",
        )
    with _roster(_entry(mid=7, space_id=2)):
        foreign = APIClient().post(
            reverse("checkin:lookup", args=[space.slug]), {"name": "Ada Example"}, format="json",
        )

    assert [row["mid"] for row in both.json()] == [8]
    assert foreign.status_code == 200 and foreign.json() == []


# ------------------------------------------------------------ staff review card


def _pending_row(space, staff, request_id):
    client = APIClient()
    client.force_authenticate(staff)
    response = client.get(f"/api/v1/admin/makerspace/{space.id}/pending-requests")
    assert response.status_code == 200, response.data
    return next(row for row in response.data["results"] if row["id"] == request_id)


def test_staff_see_the_roster_name_and_project_for_a_checkin_request():
    space = _space("mx-review-checkin", MODE_CHECKED_IN)
    staff = make_member("mx-review-checkin-staff", space)
    product = make_product(space)
    with _roster(_entry()):
        submitted = _post(space, {**_checkin_body(product), "name": "ada   EXAMPLE"})
    assert submitted.status_code == 201, submitted.content

    row = _pending_row(space, staff, HardwareRequest.objects.get(makerspace=space).id)

    assert row["requester_display"] == "Ada Example"
    assert (row["requester_contact_email"], row["requester_contact_phone"]) == ("", "")
    assert row["requester_contact_verified"] is False
    assert (row["checkin_purpose"], row["checkin_project_name"]) == ("Working on a project", "Metrocard")
    assert row["checkin_verified_at"]
    assert not row["requester_username"].startswith("checkin_")


def test_staff_see_an_unverified_contact_for_an_account_less_request():
    space = _space("mx-review-anyone", MODE_ANYONE)
    staff = make_member("mx-review-anyone-staff", space)
    product = make_product(space)
    assert _post(space, _contact_body(product)).status_code == 201

    row = _pending_row(space, staff, HardwareRequest.objects.get(makerspace=space).id)

    assert row["requester_display"] == "Ada Lovelace"
    assert row["requester_contact_email"] == "ada@example.test"
    assert row["requester_contact_verified"] is False
    assert (row["checkin_purpose"], row["checkin_project_name"], row["checkin_verified_at"]) == ("", "", None)


def test_staff_see_the_account_for_a_signed_in_request():
    space = _space("mx-review-account", MODE_DISABLED)
    staff = make_member("mx-review-account-staff", space)
    product = make_product(space)
    user, client = _signed_in("mx-review-borrower")
    spoof = {**_contact_body(product), "checkin_mid": 443, "name": "Ada Example"}
    with _roster(_entry()) as fetch:
        assert _post(space, spoof, client=client).status_code == 201
    fetch.assert_not_called()

    request = HardwareRequest.objects.get(makerspace=space)
    row = _pending_row(space, staff, request.id)

    assert request.requester == user and request.checkin_identity is None
    assert row["requester_display"] == "Signed In"
    assert row["requester_contact_email"] == user.email
    assert row["requester_contact_verified"] is True

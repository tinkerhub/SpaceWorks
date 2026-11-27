"""2026-11 check-in gaps.

7. The roster lookup fails closed, with the borrow submit's own response, when no surface
   on the space could consume the identity it confirms.
8. A body built for the OTHER account-less mode (the operator switched modes mid-visit)
   is a typed 409 `request_mode_changed`, never field errors -- and a correct submission,
   with or without stray fields, can never trip it.
"""

from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.request_access import MODE_ANYONE, MODE_CHECKED_IN
from tests.return_helpers import make_product, make_space

pytestmark = pytest.mark.django_db

CONSUMERLESS = ["public_inventory", "staff_admin", "scanner", "evidence_uploads", "qr_management"]


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


def _space(slug, mode, modules, *, self_checkout=False):
    space = make_space(slug)
    space.enabled_modules = list(modules)
    space.enabled_features = ["inventory.self_checkout"] if self_checkout else []
    space.public_request_mode = mode
    space.checkin_space_id = 1 if mode == MODE_CHECKED_IN else None
    space.save()
    return space


def _lookup(space):
    return APIClient().post(reverse("checkin:lookup", args=[space.slug]), {"name": "Ada Example"}, format="json")


def _submit(space, body, key="k1"):
    return APIClient().post(
        reverse("hardware_requests:request-submit", args=[space.slug]), body, format="json", HTTP_IDEMPOTENCY_KEY=key,
    )


# --- 7. lookup fails closed like submit ----------------------------------------


def test_lookup_refuses_exactly_like_submit_when_nothing_consumes_the_identity():
    space = _space("gap-lookup-off", MODE_CHECKED_IN, CONSUMERLESS)
    product = make_product(space)
    with patch("apps.checkin.client.fetch_roster") as fetch:
        lookup = _lookup(space)
        submit = _submit(space, {"checkin_mid": 1, "name": "Ada Example", "items": [{"product_id": product.id, "quantity": 1}]})

    assert lookup.status_code == submit.status_code == 400
    assert lookup.json() == submit.json() == {"module": "request_workflow is disabled for this makerspace."}
    fetch.assert_not_called()


@pytest.mark.parametrize("modules, self_checkout", [
    (CONSUMERLESS + ["request_workflow"], False),
    (CONSUMERLESS + ["machines", "machine_service"], False),
    (CONSUMERLESS, True),
])
def test_lookup_stays_available_while_any_consumer_is_on(modules, self_checkout):
    space = _space(f"gap-lookup-on-{len(modules)}-{int(self_checkout)}", MODE_CHECKED_IN, modules, self_checkout=self_checkout)
    with patch("apps.checkin.client.fetch_roster", return_value=[]):
        response = _lookup(space)
    assert response.status_code == 200
    assert response.json() == []


# --- 8. stale-mode bodies ------------------------------------------------------


def _items(product):
    return [{"product_id": product.id, "quantity": 1}]


def test_a_stale_checkin_form_on_an_anyone_space_is_told_to_reload():
    space = _space("gap-stale-anyone", MODE_ANYONE, CONSUMERLESS + ["request_workflow"])
    product = make_product(space)

    response = _submit(space, {"checkin_mid": 443, "name": "Ada Example", "requested_for": "Bench", "items": _items(product)})

    assert response.status_code == 409
    assert response.json() == {
        "detail": "This makerspace changed how requests work. Reload the page.",
        "code": "request_mode_changed",
    }
    assert not HardwareRequest.objects.filter(makerspace=space).exists()


def test_a_stale_contact_form_on_a_checked_in_space_is_told_to_reload():
    space = _space("gap-stale-checkin", MODE_CHECKED_IN, CONSUMERLESS + ["request_workflow"])
    product = make_product(space)
    with patch("apps.checkin.client.fetch_roster") as fetch:
        response = _submit(space, {"contact_name": "Ada", "contact_email": "ada@example.test", "items": _items(product)})
    assert response.status_code == 409
    assert response.json()["code"] == "request_mode_changed"
    fetch.assert_not_called()


@pytest.mark.parametrize("extra", [
    {},
    {"website": "", "contact_phone": "", "requested_for": "Bench"},
    {"name": "Ada Example"},          # a stray check-in-ish field without a mid
    {"checkin_mid": 443},             # a stray mid next to this mode's own contact fields
])
def test_a_correct_account_less_submission_is_unchanged(extra):
    space = _space(f"gap-anyone-ok-{len(extra)}-{'mid' if 'checkin_mid' in extra else 'x'}", MODE_ANYONE,
                   CONSUMERLESS + ["request_workflow"])
    product = make_product(space)
    body = {"contact_name": "Ada Lovelace", "contact_email": "ada@example.test", "items": _items(product), **extra}

    response = _submit(space, body)

    assert response.status_code == 201, response.content
    assert "public_token" in response.json()


def test_an_incomplete_account_less_form_still_gets_its_field_errors():
    # Missing contact details with NO check-in field is an ordinary validation error.
    space = _space("gap-anyone-incomplete", MODE_ANYONE, CONSUMERLESS + ["request_workflow"])
    product = make_product(space)
    response = _submit(space, {"contact_name": "Ada", "items": _items(product)})
    assert response.status_code == 400
    assert "contact_email" in response.json()

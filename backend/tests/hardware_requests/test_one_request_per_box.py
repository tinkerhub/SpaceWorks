"""One request per box (owner decision, 2026-11).

A container assigned to an open request (accepted, issued or partially returned) cannot
be assigned to another until that request is returned, closed or cancelled. Shared
assignments made before the rule stay valid: they still issue and return.
"""
from unittest.mock import Mock

import pytest

from apps.boxes.models import BoxScan
from apps.hardware_requests.models import HardwareRequest
from tests.return_helpers import make_return_evidence, return_payload, return_url
from tests.test_issue import (
    assign_box_url,
    assign_scanned_box,
    authenticated_client,
    issue_payload,
    issue_url,
    make_accepted_request,
    make_box,
    make_issue_evidence,
    make_member,
    make_product,
    make_space,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setattr("apps.evidence.storage.object_exists", Mock(return_value=True))
    space = make_space("one-box")
    admin = make_member("one-box-admin", space)
    product = make_product(space, total_quantity=8, available_quantity=8)
    return space, admin, product, authenticated_client(admin)


def _accepted(space, product):
    product.refresh_from_db()  # the helper writes buckets from the in-memory row
    return make_accepted_request(space, product, 1)


def _assign(client, request, box):
    return client.post(assign_box_url(request), {"box_code": box.code}, format="json")


def _issue(client, space, admin, request):
    return client.post(issue_url(request), issue_payload(make_issue_evidence(space, admin)), format="json")


def _return(client, space, admin, request):
    request.refresh_from_db()
    payload = return_payload(request, make_return_evidence(space, admin))
    return client.post(return_url(request), payload, format="json")


def test_second_accepted_request_is_refused_a_held_box_by_name(desk):
    space, _admin, product, client = desk
    box = make_box(space)
    first = _accepted(space, product)
    second = _accepted(space, product)
    assert _assign(client, first, box).status_code == 200
    scans = BoxScan.objects.count()

    response = _assign(client, second, box)

    assert response.status_code == 400
    assert response.data["code"] == "box_validation_error"
    assert f"request #{first.pk}" in response.data["detail"]
    second.refresh_from_db()
    assert second.assigned_box_id is None
    assert BoxScan.objects.count() == scans


def test_box_out_on_a_loan_names_the_request(desk):
    space, admin, product, client = desk
    box = make_box(space)
    first = _accepted(space, product)
    assert _assign(client, first, box).status_code == 200
    assert _issue(client, space, admin, first).status_code == 200

    response = _assign(client, _accepted(space, product), box)

    assert response.status_code == 409
    assert response.data["code"] == "box_unavailable"
    assert f"request #{first.pk}" in response.data["detail"]


def test_box_frees_after_its_request_is_returned(desk):
    space, admin, product, client = desk
    box = make_box(space)
    first = _accepted(space, product)
    assert _assign(client, first, box).status_code == 200
    assert _issue(client, space, admin, first).status_code == 200
    returned = _return(client, space, admin, first)
    assert returned.status_code == 200, returned.data

    assert _assign(client, _accepted(space, product), box).status_code == 200


def test_box_frees_after_its_request_is_cancelled(desk):
    space, _admin, product, client = desk
    box = make_box(space)
    first = _accepted(space, product)
    assert _assign(client, first, box).status_code == 200
    cancelled = client.post(
        f"/api/v1/admin/requests/{first.pk}/cancel", {"reason": "No longer needed."}, format="json"
    )
    assert cancelled.status_code == 200, cancelled.data

    assert _assign(client, _accepted(space, product), box).status_code == 200


def test_box_frees_after_its_request_is_closed_with_issue(desk):
    space, _admin, product, client = desk
    box = make_box(space)
    first = _accepted(space, product)
    assert _assign(client, first, box).status_code == 200
    HardwareRequest.objects.filter(pk=first.pk).update(status=HardwareRequest.Status.CLOSED_WITH_ISSUE)

    assert _assign(client, _accepted(space, product), box).status_code == 200


def test_legacy_shared_box_still_rescans_issues_and_returns(desk):
    space, admin, product, client = desk
    box = make_box(space)
    first = _accepted(space, product)
    second = _accepted(space, product)
    # Seeded directly: a pair that shared the box before the rule existed.
    assign_scanned_box(first, box, admin)
    assign_scanned_box(second, box, admin)

    # Re-scanning the box a request already holds is not a new assignment.
    assert _assign(client, second, box).status_code == 200
    assert _issue(client, space, admin, first).status_code == 200
    # Only one loan may be out per box, exactly as before the rule.
    assert _issue(client, space, admin, second).status_code == 409
    assert _return(client, space, admin, first).status_code == 200
    assert _issue(client, space, admin, second).status_code == 200
    assert _return(client, space, admin, second).status_code == 200
    second.refresh_from_db()
    assert second.status == HardwareRequest.Status.RETURNED


def test_container_list_reports_the_holding_request(desk):
    space, _admin, product, client = desk
    held, free = make_box(space, "A held"), make_box(space, "B free")
    first = _accepted(space, product)
    assert _assign(client, first, held).status_code == 200

    listed = client.get(f"/api/v1/admin/makerspace/{space.pk}/containers")
    detail = client.get(f"/api/v1/admin/containers/{held.pk}")

    holders = {row["id"]: row["held_by_request_id"] for row in listed.data["results"]}
    assert holders == {held.pk: first.pk, free.pk: None}
    assert detail.data["held_by_request_id"] == first.pk

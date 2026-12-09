from unittest.mock import Mock

import pytest

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.boxes.models import BoxScan, QrCode
from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset, TrackingMode
from tests.handout_roles import make_handout_member
from tests.test_issue import (
    assign_box_url,
    assign_scanned_box,
    authenticated_client,
    issue_url,
    make_accepted_request,
    make_box,
    make_issue_evidence,
    make_member,
    make_product,
    make_space,
)
from tests.test_serialized_handout import make_asset, make_asset_qr

pytestmark = pytest.mark.django_db


@pytest.fixture
def handover(monkeypatch):
    monkeypatch.setattr("apps.evidence.storage.object_exists", Mock(return_value=True))
    space = make_space("short-handover")
    actor = make_member("short-desk", space)
    return space, actor


@pytest.mark.parametrize("surface", ["admin", "guest-admin"])
def test_short_handover_preserves_acceptance_and_releases_only_sound_units(handover, surface):
    space, actor = handover
    if surface == "guest-admin":
        actor = make_handout_member("guest-short-desk", space)
    product = make_product(space)
    request = make_accepted_request(space, product, 3)
    other = make_accepted_request(space, product, 1)
    line = request.items.get()
    response = authenticated_client(actor).post(
        f"/api/v1/{surface}/requests/{request.pk}/issue",
        {
            "evidence_id": make_issue_evidence(space, actor).pk,
            "issue_quantities": {str(line.pk): 1},
            "short_reason": "  Borrower only needed one.  ",
            "rejects": [{"item_id": line.pk, "broken": 1}],
        },
        format="json",
    )

    assert response.status_code == 200, response.data
    line.refresh_from_db()
    product.refresh_from_db()
    other.refresh_from_db()
    assert (line.accepted_quantity, line.issued_quantity, line.needs_fix_quantity) == (3, 1, 1)
    assert (product.available_quantity, product.reserved_quantity, product.issued_quantity) == (2, 1, 1)
    assert other.status == HardwareRequest.Status.ACCEPTED
    short = AuditLog.objects.get(action="request.issued_short", target_id=str(request.pk))
    assert short.actor_id == actor.pk and short.makerspace_id == space.pk
    assert short.meta == {
        "item_id": line.pk, "accepted": 3, "issued": 1, "released": 1,
        "reason": "Borrower only needed one.",
    }
    issued = AuditLog.objects.get(action="request.issued", target_id=str(request.pk))
    assert issued.meta["stock"][0]["before"]["reserved_quantity"] == 4
    assert issued.meta["stock"][0]["after"]["available_quantity"] == 2


@pytest.mark.parametrize(("count", "reason", "broken", "detail"), [
    (1, " ", 0, "requires a reason"),
    (0, "Nothing collected", 0, "Cancel the accepted request"),
    (3, "", 1, "between 0 and 2"),
    (4, "", 0, "between 0 and 3"),
])
def test_invalid_short_handover_leaves_the_reservation(handover, count, reason, broken, detail):
    space, actor = handover
    product = make_product(space)
    request = make_accepted_request(space, product, 3)
    line = request.items.get()
    response = authenticated_client(actor).post(
        issue_url(request),
        {
            "evidence_id": make_issue_evidence(space, actor).pk,
            "issue_quantities": {str(line.pk): count},
            "short_reason": reason,
            "rejects": [{"item_id": line.pk, "broken": broken}],
        },
        format="json",
    )

    assert response.status_code == 400
    assert detail in response.data["detail"]
    request.refresh_from_db()
    product.refresh_from_db()
    assert request.status == HardwareRequest.Status.ACCEPTED
    assert (product.reserved_quantity, product.issued_quantity) == (3, 0)


@pytest.mark.parametrize("extra_scan", [False, True])
def test_individual_short_handover_requires_exactly_the_issued_scans(handover, extra_scan):
    space, actor = handover
    product = make_product(
        space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=3, available_quantity=3,
    )
    assets = [make_asset(space, product) for _ in range(3)]
    qrs = [make_asset_qr(space, asset) for asset in assets]
    request = make_accepted_request(space, product, 3)
    line = request.items.get()
    response = authenticated_client(actor).post(
        issue_url(request),
        {
            "evidence_id": make_issue_evidence(space, actor).pk,
            "issue_quantities": {str(line.pk): 1},
            "short_reason": "One unit collected",
            "asset_qr_payloads": [qr.payload for qr in qrs[:2 if extra_scan else 1]],
            "rejects": [{"asset_qr_payload": qrs[2].payload}],
        },
        format="json",
    )
    product.refresh_from_db()
    for asset in assets:
        asset.refresh_from_db()

    if extra_scan:
        assert response.status_code == 400
        assert all(asset.status == InventoryAsset.Status.AVAILABLE for asset in assets)
        assert (product.available_quantity, product.reserved_quantity) == (0, 3)
    else:
        assert response.status_code == 200, response.data
        assert [asset.status for asset in assets] == ["issued", "available", "maintenance"]
        assert (product.available_quantity, product.reserved_quantity) == (1, 0)
        assert list(line.asset_links.values_list("asset_id", flat=True)) == [assets[0].pk]


def test_duplicate_counted_reject_is_refused(handover):
    space, actor = handover
    product = make_product(space)
    request = make_accepted_request(space, product, 3)
    line = request.items.get()
    response = authenticated_client(actor).post(
        issue_url(request),
        {
            "evidence_id": make_issue_evidence(space, actor).pk,
            "rejects": [{"item_id": line.pk, "broken": 1}, {"item_id": line.pk, "broken": 2}],
        },
        format="json",
    )

    assert response.status_code == 400 and "rejects" in response.data
    product.refresh_from_db()
    assert product.reserved_quantity == 3


def test_restriction_committed_after_approval_blocks_handover(handover):
    space, actor = handover
    product = make_product(space)
    request = make_accepted_request(space, product, 2)
    User.objects.filter(pk=request.requester_id).update(access_status=User.AccessStatus.RESTRICTED)
    response = authenticated_client(actor).post(
        issue_url(request), {"evidence_id": make_issue_evidence(space, actor).pk}, format="json",
    )

    assert response.status_code == 403 and response.data["code"] == "requester_blocked"
    product.refresh_from_db()
    assert product.reserved_quantity == 2


def test_deactivated_box_is_refused_with_provenance_and_legacy_issue_uses_saved_assignment(handover):
    space, actor = handover
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    assign_scanned_box(request, box, actor)
    box.is_active = False
    box.save(update_fields=["is_active"])

    data = {
        "evidence_id": make_issue_evidence(space, actor).pk,
        "expected_box_id": box.pk,
        "expected_assignment_revision": BoxScan.objects.get(request=request).pk,
    }
    client = authenticated_client(actor)
    response = client.post(issue_url(request), data, format="json")

    assert response.status_code == 400
    assert "Assigned box is inactive" in response.data["detail"]
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.ACCEPTED
    legacy = client.post(issue_url(request), {"evidence_id": data["evidence_id"]}, format="json")
    assert legacy.status_code == 200 and legacy.data["status"] == "issued", legacy.data


def test_revoked_box_label_cannot_create_assignment(handover):
    space, actor = handover
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    QrCode.objects.create(
        makerspace=space, payload=box.code, target_type=QrCode.TargetType.BOX,
        target_id=box.pk, status=QrCode.Status.REVOKED,
    )

    response = authenticated_client(actor).post(
        assign_box_url(request), {"box_code": box.code}, format="json",
    )

    assert response.status_code == 400
    request.refresh_from_db()
    assert request.assigned_box_id is None


def test_zero_quantity_on_one_line_releases_stock_while_unspecified_line_issues(handover):
    space, actor = handover
    product = make_product(space)
    second = make_product(space, name="Clamp", available_quantity=4, reserved_quantity=1)
    request = make_accepted_request(space, product, 1)
    omitted = request.items.create(product=second, requested_quantity=1, accepted_quantity=1)
    released = request.items.get(product=product)

    response = authenticated_client(actor).post(
        issue_url(request), {
            "evidence_id": make_issue_evidence(space, actor).pk,
            "issue_quantities": {str(released.pk): 0},
            "short_reason": "Clamp only",
        }, format="json",
    )

    assert response.status_code == 200, response.data
    released.refresh_from_db()
    omitted.refresh_from_db()
    assert (released.accepted_quantity, released.issued_quantity) == (1, 0)
    assert (omitted.accepted_quantity, omitted.issued_quantity) == (1, 1)
    product.refresh_from_db()
    assert (product.available_quantity, product.reserved_quantity) == (5, 0)

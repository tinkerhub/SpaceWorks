"""Per-unit broken reject at handover for individually tracked items."""
from unittest.mock import Mock

import pytest
from django.db import transaction

from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from tests.return_helpers import authenticated_client
from tests.test_serialized_handout import (
    issue_url,
    make_accepted_request,
    make_asset,
    make_asset_qr,
    make_issue_evidence,
    make_member,
    make_product,
    make_space,
)

pytestmark = pytest.mark.django_db


def _fully_reserved_units(slug, monkeypatch):
    """Two registered units, both reserved by one accepted request: no spare to swap in."""
    makerspace = make_space(slug)
    admin = make_member(f"{slug}-admin", makerspace)
    product = make_product(
        makerspace, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=2, available_quantity=2
    )
    good, broken = make_asset(makerspace, product), make_asset(makerspace, product)
    request = make_accepted_request(makerspace, product, 2, admin)
    monkeypatch.setattr("apps.evidence.storage.object_exists", Mock(return_value=True))
    return makerspace, admin, product, request, (good, make_asset_qr(makerspace, good)), (
        broken, make_asset_qr(makerspace, broken)
    )


def _post(admin, request, evidence, issued, rejects):
    return authenticated_client(admin).post(
        issue_url(request),
        {"evidence_id": evidence.id, "asset_qr_payloads": issued, "rejects": rejects},
        format="json",
    )


@pytest.mark.parametrize(
    ("disposition", "status", "bucket"),
    [
        ("needs_fix", InventoryAsset.Status.MAINTENANCE, "needs_fix_quantity"),
        ("remove", InventoryAsset.Status.DAMAGED, "damaged_quantity"),
    ],
)
def test_broken_unit_is_rejected_by_qr_and_rest_issued(monkeypatch, disposition, status, bucket):
    makerspace, admin, product, request, (good, good_qr), (broken, broken_qr) = (
        _fully_reserved_units(f"unit-reject-{disposition}", monkeypatch)
    )
    evidence = make_issue_evidence(makerspace, admin)

    response = _post(
        admin, request, evidence, [good_qr.payload],
        [{"asset_qr_payload": broken_qr.payload, "disposition": disposition}],
    )

    assert response.status_code == 200, response.data
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.ISSUED
    good.refresh_from_db()
    broken.refresh_from_db()
    assert (good.status, broken.status) == (InventoryAsset.Status.ISSUED, status)
    product.refresh_from_db()
    assert (product.reserved_quantity, product.issued_quantity, product.available_quantity) == (0, 1, 0)
    assert getattr(product, bucket) == 1
    item = request.items.get()
    assert item.accepted_quantity == 2
    assert item.issued_quantity == 1
    assert item.needs_fix_quantity == (1 if disposition == "needs_fix" else 0)
    # Buckets still match the serialized rows: reconcile changes nothing.
    with transaction.atomic():
        locked = InventoryProduct.objects.select_for_update().get(pk=product.pk)
        before = [getattr(locked, field) for field in availability.ASSET_QUANTITY_FIELDS]
        availability.reconcile_individual_product_from_assets(locked)
        assert [getattr(locked, field) for field in availability.ASSET_QUANTITY_FIELDS] == before

    reject_log = AuditLog.objects.get(action="asset.rejected_at_handover")
    assert reject_log.target_id == str(broken.pk)
    assert reject_log.meta["disposition"] == disposition
    assert reject_log.meta["status"] == status
    issued_log = AuditLog.objects.get(action="request.issued", target_id=str(request.pk))
    assert issued_log.meta["rejects"] == [
        {
            "item_id": item.pk,
            "product_id": product.pk,
            "asset_id": broken.pk,
            "quantity": 1,
            "disposition": disposition,
        }
    ]


def test_unit_cannot_be_both_issued_and_rejected(monkeypatch):
    makerspace, admin, product, request, (_good, good_qr), _broken = _fully_reserved_units(
        "unit-reject-both", monkeypatch
    )
    evidence = make_issue_evidence(makerspace, admin)

    response = _post(
        admin, request, evidence, [good_qr.payload],
        [{"asset_qr_payload": good_qr.payload}],
    )

    assert response.status_code == 400
    product.refresh_from_db()
    assert (product.reserved_quantity, product.issued_quantity) == (2, 0)


def test_every_unit_rejected_refuses_the_issue(monkeypatch):
    makerspace, admin, product, request, (good, good_qr), (_b, broken_qr) = _fully_reserved_units(
        "unit-reject-all", monkeypatch
    )
    evidence = make_issue_evidence(makerspace, admin)

    response = _post(
        admin, request, evidence, [],
        [{"asset_qr_payload": good_qr.payload}, {"asset_qr_payload": broken_qr.payload}],
    )

    assert response.status_code == 400
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.ACCEPTED
    good.refresh_from_db()
    assert good.status == InventoryAsset.Status.AVAILABLE
    product.refresh_from_db()
    assert (product.reserved_quantity, product.needs_fix_quantity) == (2, 0)


def test_unit_reject_for_unit_not_on_the_request_is_refused(monkeypatch):
    makerspace, admin, product, request, (_g, good_qr), _broken = _fully_reserved_units(
        "unit-reject-foreign", monkeypatch
    )
    other = make_product(makerspace, name="Other", tracking_mode=TrackingMode.INDIVIDUAL)
    stranger_qr = make_asset_qr(makerspace, make_asset(makerspace, other))
    evidence = make_issue_evidence(makerspace, admin)

    response = _post(
        admin, request, evidence, [good_qr.payload],
        [{"asset_qr_payload": stranger_qr.payload}],
    )

    assert response.status_code == 400
    product.refresh_from_db()
    assert product.reserved_quantity == 2
    assert InventoryAsset.objects.filter(status=InventoryAsset.Status.ISSUED).count() == 0

"""A direct loan stays returnable when staff moved a loaned unit out of ISSUED meanwhile."""
import pytest
from django.db import transaction
from django.test import override_settings

from apps.audit.models import AuditLog
from apps.hardware_requests.direct_loan_serializers import DirectLoanSerializer
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, TrackingMode
from tests.test_admin_direct_loans import (
    allow_uploaded,
    authed,
    direct_payload,
    direct_url,
    make_admin,
    make_asset_qr,
    make_product,
    make_return_evidence,
    make_space,
    return_body,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_api_client_auth")]


@pytest.fixture
def no_api_client_auth():
    with override_settings(API_CLIENT_AUTH_REQUIRED=False):
        yield


def _two_unit_loan(slug):
    makerspace = make_space(slug)
    admin = make_admin(makerspace)
    product = make_product(makerspace, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=2, available_quantity=2)
    kept = InventoryAsset.objects.create(makerspace=makerspace, product=product, asset_tag=f"{slug}-A")
    moved = InventoryAsset.objects.create(makerspace=makerspace, product=product, asset_tag=f"{slug}-B")
    qr = make_asset_qr(makerspace, kept)
    client = authed(admin)
    issued = client.post(
        direct_url(makerspace),
        direct_payload(qr_payloads=[qr.payload, make_asset_qr(makerspace, moved).payload]),
        format="json",
    )
    assert issued.status_code == 201
    return makerspace, admin, client, product, PublicToolLoan.objects.get(), kept, moved, qr


def _staff_moves(asset, status):
    with transaction.atomic():
        availability.move_asset_status(InventoryAsset.objects.select_for_update().get(pk=asset.pk), status)


@pytest.mark.parametrize(
    ("status", "counter", "request_status"),
    [
        (InventoryAsset.Status.MAINTENANCE, "returned_quantity", HardwareRequest.Status.RETURNED),
        (InventoryAsset.Status.LOST, "missing_quantity", HardwareRequest.Status.CLOSED_WITH_ISSUE),
    ],
)
def test_departed_unit_is_settled_and_the_rest_returns(monkeypatch, status, counter, request_status):
    makerspace, admin, client, product, loan, kept, moved, qr = _two_unit_loan(f"departed-{status}")
    _staff_moves(moved, status)

    row = DirectLoanSerializer(loan).data["return_items"][0]
    assert row["remaining_quantity"] == 1
    assert [asset["asset_id"] for asset in row["assets"]] == [kept.pk]
    assert row["departed_assets"] == [{"asset_id": moved.pk, "asset_tag": moved.asset_tag, "status": status}]

    allow_uploaded(monkeypatch)
    item = loan.request.items.get()
    response = client.post(
        f"/api/v1/admin/direct-loans/{loan.id}/return",
        return_body(
            make_return_evidence(makerspace, admin),
            qr_payload=qr.payload,
            resolutions=[{"item_id": item.id, "returned": 1, "assets": [{"asset_id": kept.pk, "outcome": "returned"}]}],
        ),
        format="json",
    )

    assert response.status_code == 200, response.data
    loan.refresh_from_db()
    assert loan.status == PublicToolLoan.Status.RETURNED
    loan.request.refresh_from_db()
    assert loan.request.status == request_status
    item.refresh_from_db()
    assert getattr(item, counter) == (2 if counter == "returned_quantity" else 1)
    moved.refresh_from_db()
    assert moved.status == status  # the settlement never touches the unit or the buckets again
    product.refresh_from_db()
    assert product.issued_quantity == 0
    assert product.available_quantity == 1
    assert AuditLog.objects.filter(action="asset.settled_at_return", target_id=str(moved.pk)).count() == 1


def test_loan_whose_every_unit_departed_returns_with_no_resolutions(monkeypatch):
    makerspace, admin, client, _product, loan, kept, moved, qr = _two_unit_loan("departed-all")
    _staff_moves(kept, InventoryAsset.Status.MAINTENANCE)
    _staff_moves(moved, InventoryAsset.Status.DAMAGED)
    row = DirectLoanSerializer(loan).data["return_items"][0]
    assert row["remaining_quantity"] == 0
    allow_uploaded(monkeypatch)

    response = client.post(
        f"/api/v1/admin/direct-loans/{loan.id}/return",
        return_body(make_return_evidence(makerspace, admin), qr_payload=qr.payload, resolutions=[]),
        format="json",
    )

    assert response.status_code == 200, response.data
    item = loan.request.items.get()
    assert (item.returned_quantity, item.damaged_quantity, item.missing_quantity) == (1, 1, 0)
    loan.request.refresh_from_db()
    assert loan.request.status == HardwareRequest.Status.CLOSED_WITH_ISSUE

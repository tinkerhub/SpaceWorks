"""Every unit flipped at return is audited, and a direct-loan return audits its transition."""
import pytest
from django.test import override_settings

from apps.audit.models import AuditLog
from apps.hardware_requests.models import PublicToolLoan, ReturnEvent
from apps.inventory.models import InventoryAsset, TrackingMode
from tests.return_helpers import authenticated_client, return_payload, return_url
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
from tests.test_individual_asset_returns import _issue_assets
from tests.test_individual_asset_returns import make_return_evidence as make_reviewed_return_evidence
from tests.test_serialized_handout import setup_individual_issue

pytestmark = pytest.mark.django_db


def test_reviewed_return_audits_each_asset_by_outcome(monkeypatch):
    makerspace, admin, _, request, issue_evidence = setup_individual_issue("asset-audit-reviewed", quantity=2)
    kept, broken = _issue_assets(monkeypatch, admin, request, issue_evidence, quantity=2)
    item = request.items.get()
    payload = return_payload(request, make_reviewed_return_evidence(makerspace, admin), remark="One cracked.")
    payload["resolutions"] = [{
        "item_id": item.id, "returned": 1, "damaged": 1, "missing": 0,
        "assets": [{"asset_id": kept.id, "outcome": "returned"}, {"asset_id": broken.id, "outcome": "damaged"}],
    }]

    response = authenticated_client(admin).post(return_url(request), payload, format="json")

    assert response.status_code == 200, response.data
    event = ReturnEvent.objects.get(request=request)
    returned_log = AuditLog.objects.get(action="asset.returned", target_id=str(kept.pk))
    damaged_log = AuditLog.objects.get(action="asset.damaged", target_id=str(broken.pk))
    for log, status in ((returned_log, "available"), (damaged_log, "damaged")):
        assert log.actor == admin
        assert log.meta["request_id"] == request.pk
        assert log.meta["request_item_id"] == item.pk
        assert log.meta["return_event_id"] == event.pk
        assert log.meta["status"] == status


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_direct_loan_return_audits_assets_and_request_transition(monkeypatch):
    makerspace = make_space("asset-audit-direct")
    admin = make_admin(makerspace)
    product = make_product(makerspace, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=2, available_quantity=2)
    unit_a = InventoryAsset.objects.create(makerspace=makerspace, product=product, asset_tag="AUD-A")
    unit_b = InventoryAsset.objects.create(makerspace=makerspace, product=product, asset_tag="AUD-B")
    qr_a, qr_b = make_asset_qr(makerspace, unit_a), make_asset_qr(makerspace, unit_b)
    client = authed(admin)
    assert client.post(direct_url(makerspace), direct_payload(qr_payloads=[qr_a.payload, qr_b.payload]), format="json").status_code == 201
    loan = PublicToolLoan.objects.get()
    item = loan.request.items.get()
    allow_uploaded(monkeypatch)

    response = client.post(
        f"/api/v1/admin/direct-loans/{loan.id}/return",
        return_body(
            make_return_evidence(makerspace, admin),
            qr_payload=qr_a.payload,
            resolutions=[{
                "item_id": item.id, "returned": 1, "missing": 1,
                "assets": [{"asset_id": unit_a.id, "outcome": "returned"}, {"asset_id": unit_b.id, "outcome": "missing"}],
            }],
        ),
        format="json",
    )

    assert response.status_code == 200, response.data
    assert AuditLog.objects.filter(action="asset.returned", target_id=str(unit_a.pk)).count() == 1
    assert AuditLog.objects.filter(action="asset.lost", target_id=str(unit_b.pk)).count() == 1
    transition = AuditLog.objects.get(action="request.closed_with_issue", target_id=str(loan.request_id))
    assert transition.meta["loan_id"] == loan.pk
    assert transition.meta["return_event_id"] == ReturnEvent.objects.get(request=loan.request).pk


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_direct_loan_quantity_return_audits_request_returned(monkeypatch):
    makerspace = make_space("asset-audit-direct-qty")
    admin = make_admin(makerspace)
    product = make_product(makerspace)
    client = authed(admin)
    assert client.post(
        direct_url(makerspace), direct_payload(items=[{"product_id": product.id, "quantity": 1}]), format="json"
    ).status_code == 201
    loan = PublicToolLoan.objects.get()
    allow_uploaded(monkeypatch)

    response = client.post(
        f"/api/v1/admin/direct-loans/{loan.id}/return",
        return_body(make_return_evidence(makerspace, admin), loan=loan),
        format="json",
    )

    assert response.status_code == 200, response.data
    log = AuditLog.objects.get(action="request.returned", target_id=str(loan.request_id))
    assert log.meta["loan_id"] == loan.pk

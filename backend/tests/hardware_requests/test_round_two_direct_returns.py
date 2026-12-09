import pytest
from django.urls import reverse

from apps.boxes.models import QrCode, QrScanEvent
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan, ReturnEvent
from apps.inventory.models import InventoryAsset, TrackingMode
from tests.return_helpers import make_return_evidence
from tests.test_issue import (
    authenticated_client,
    make_box,
    make_issue_evidence,
    make_member,
    make_product,
    make_space,
)
from tests.test_public_self_checkout import eligible_member
from tests.test_serialized_handout import make_asset, make_asset_qr

pytestmark = pytest.mark.django_db


def _desk(slug):
    makerspace = make_space(slug)
    makerspace.enabled_features = ["inventory.self_checkout"]
    makerspace.save(update_fields=["enabled_features"])
    actor = make_member(f"{slug}-actor", makerspace)
    return makerspace, actor, authenticated_client(actor), eligible_member(makerspace)


def test_direct_return_scan_requirement_matches_usable_container_label():
    space, actor, client, borrower = _desk("direct-scan-rule")
    box = make_box(space)
    issued = client.post(reverse("hardware_requests:direct-loans", args=[space.pk]), {
        "borrower_id": borrower.pk, "evidence_id": make_issue_evidence(space, actor).pk,
        "container_id": box.pk,
    }, format="json")
    assert issued.status_code == 201, issued.data
    assert issued.data["return_scan_required"] is False
    qr = QrCode.objects.create(makerspace=space, target_type="box", target_id=box.pk, payload=box.code)
    assert client.get(reverse("hardware_requests:direct-loans", args=[space.pk])).data["results"][0][
        "return_scan_required"
    ] is True
    QrCode.objects.filter(pk=qr.pk).update(status=QrCode.Status.REVOKED)
    result = client.post(reverse("hardware_requests:direct-loan-return", args=[issued.data["id"]]), {
        "notes": "Empty container returned", "evidence_id": make_return_evidence(space, actor).pk,
    }, format="json")
    assert result.status_code == 200, result.data


@pytest.mark.parametrize("legacy_fk", [True, False], ids=["legacy-qr-fk", "no-label"])
def test_legacy_direct_return_accepts_the_original_label_contract(legacy_fk):
    space, actor, client, borrower = _desk("direct-legacy-return")
    product = make_product(space)
    other = make_product(space, name="Unrelated item")
    qr = QrCode.objects.create(makerspace=space, target_type="product", target_id=other.pk)
    issued = client.post(reverse("hardware_requests:direct-loans", args=[space.pk]), {
        "borrower_id": borrower.pk, "evidence_id": make_issue_evidence(space, actor).pk,
        "items": [{"product_id": product.pk, "quantity": 1}],
    }, format="json")
    assert issued.status_code == 201, issued.data
    loan = PublicToolLoan.objects.get(pk=issued.data["id"])
    assert loan.qr_ids == []
    if legacy_fk:
        PublicToolLoan.objects.filter(pk=loan.pk).update(qr_code=qr)
    listing = client.get(reverse("hardware_requests:direct-loans", args=[space.pk]))
    assert listing.status_code == 200, listing.data
    entry = listing.data["results"][0]
    assert entry["return_scan_required"] is False
    assert entry["matching_return_scan_required"] is legacy_fk

    endpoint = reverse("hardware_requests:direct-loan-return", args=[loan.pk])
    data = {
        "notes": "Tool returned at desk", "evidence_id": make_return_evidence(space, actor).pk,
        "resolutions": [{"item_id": loan.request.items.get().pk, "returned": 1}],
    }
    if not legacy_fk:
        data["qr_payload"] = qr.payload
    strict = client.post(endpoint, {**data, "allow_partial": False}, format="json")
    assert strict.status_code == 400, strict.data
    legacy = client.post(endpoint, data, format="json")
    assert legacy.status_code == 200 and legacy.data["status"] == "returned", legacy.data
    scans = QrScanEvent.objects.filter(request=loan.request, context="return")
    assert list(scans.values_list("qr_code_id", flat=True)) == ([] if legacy_fk else [qr.pk])


@pytest.mark.parametrize("returned_index", [0, 1], ids=["primary-label", "secondary-label"])
def test_partial_direct_return_releases_legacy_asset_and_qr_holds(returned_index):
    space, actor, client, borrower = _desk("direct-partial")
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=2, available_quantity=2)
    first, second = [make_asset(space, product) for _ in range(2)]
    labels = [make_asset_qr(space, asset) for asset in (first, second)]
    issued = client.post(reverse("hardware_requests:direct-loans", args=[space.pk]), {
        "borrower_id": borrower.pk, "evidence_id": make_issue_evidence(space, actor).pk,
        "qr_payloads": [label.payload for label in labels],
    }, format="json")
    assert issued.status_code == 201, issued.data
    assert issued.data["partial_return_supported"] is True
    loan = PublicToolLoan.objects.get(pk=issued.data["id"])
    legacy = PublicToolLoan.objects.get(pk=loan.pk)
    legacy.asset_ids = [*loan.asset_ids, max(loan.asset_ids) + 1]
    from apps.hardware_requests.direct_loan_serializers import DirectLoanSerializer
    assert DirectLoanSerializer(legacy).data["partial_return_supported"] is False
    item = loan.request.items.get()
    endpoint = reverse("hardware_requests:direct-loan-return", args=[loan.pk])
    released, outstanding = (first, second) if returned_index == 0 else (second, first)
    released_qr, outstanding_qr = labels[returned_index], labels[1 - returned_index]

    def returned(asset, key=None):
        data = {
            "notes": "Observed at the desk", "evidence_id": make_return_evidence(space, actor).pk,
            "qr_payload": outstanding_qr.payload,
            "resolutions": [{"item_id": item.pk, "assets": [{"asset_id": asset.pk, "outcome": "returned"}]}],
        }
        if key is not None:
            return client.post(endpoint, {**data, "allow_partial": True}, format="json", HTTP_IDEMPOTENCY_KEY=key)
        return client.post(endpoint, data, format="json")

    partial = returned(released, "partial")
    assert partial.status_code == 200, partial.data
    assert partial.data["status"] == "checked_out"
    assert partial.data["partial_return_supported"] is True
    assert returned(released, "partial").status_code == 200
    assert ReturnEvent.objects.filter(request=loan.request).count() == 1
    assert returned(outstanding, "partial").status_code == 409
    loan.refresh_from_db()
    assert loan.qr_code_id == outstanding_qr.pk
    assert loan.qr_ids == [outstanding_qr.pk]

    reissue = client.post(reverse("hardware_requests:direct-loans", args=[space.pk]), {
        "borrower_id": borrower.pk, "evidence_id": make_issue_evidence(space, actor).pk,
        "qr_payloads": [released_qr.payload],
    }, format="json")
    assert reissue.status_code == 201, reissue.data
    # 1.0.0 identifies returnable assets from loan.asset_ids and current ISSUED
    # status, without consulting item links. Both units are ISSUED again.
    assert set(InventoryAsset.objects.filter(
        pk__in=loan.asset_ids, makerspace=space, product=product, status=InventoryAsset.Status.ISSUED,
    ).values_list("pk", flat=True)) == {outstanding.pk}
    assert returned(released, "different-operation").status_code == 400
    final = returned(outstanding)
    assert final.status_code == 200, final.data
    assert final.data["status"] == "returned"
    loan.request.refresh_from_db()
    assert loan.request.status == HardwareRequest.Status.RETURNED
    assert ReturnEvent.objects.filter(request=loan.request).count() == 2
    assert set(QrScanEvent.objects.filter(
        request=loan.request, context=QrScanEvent.Context.ISSUE,
    ).values_list("qr_code_id", flat=True)) == {released_qr.pk, outstanding_qr.pk}
    released.refresh_from_db()
    assert released.status == InventoryAsset.Status.ISSUED

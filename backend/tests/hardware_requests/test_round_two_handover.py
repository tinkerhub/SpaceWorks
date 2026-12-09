import pytest
from django.urls import reverse

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.boxes.models import BoxScan, QrCode, QrScanEvent
from apps.inventory.models import TrackingMode
from tests.handout_roles import make_handout_member
from tests.return_helpers import make_return_evidence
from tests.test_issue import (
    assign_box_url,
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


def test_issue_refuses_old_confirmation_after_reassigning_to_same_box():
    space = make_space("handover-revision")
    actor = make_member("revision-desk", space)
    request = make_accepted_request(space, make_product(space), 1)
    first = make_box(space, "First")
    second = make_box(space, "Second")
    client = authenticated_client(actor)

    def assign(box):
        response = client.post(assign_box_url(request), {"box_code": box.code}, format="json")
        assert response.status_code == 200, response.data
        return response.data["assignment_revision"]

    stale = assign(first)
    assign(second)
    current = assign(first)
    assert stale != current
    data = {
        "evidence_id": make_issue_evidence(space, actor).pk,
        "expected_box_id": first.pk,
        "expected_assignment_revision": stale,
    }
    assert client.post(issue_url(request), data, format="json").status_code == 409
    request.refresh_from_db()
    assert request.issue_evidence_id is None
    data["expected_assignment_revision"] = current
    assert client.post(issue_url(request), data, format="json").status_code == 200


def test_issue_rechecks_revoked_box_label_after_assignment():
    space = make_space("handover-revoked")
    actor = make_member("revoke-desk", space)
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    qr = QrCode.objects.create(makerspace=space, payload=box.code, target_type="box", target_id=box.pk)
    client = authenticated_client(actor)
    assigned = client.post(assign_box_url(request), {"box_code": box.code}, format="json")
    assert assigned.status_code == 200
    QrCode.objects.filter(pk=qr.pk).update(status=QrCode.Status.REVOKED)

    issue = client.post(issue_url(request), {
        "evidence_id": make_issue_evidence(space, actor).pk,
        "expected_box_id": box.pk, "expected_assignment_revision": assigned.data["assignment_revision"],
    }, format="json")
    assert issue.status_code == 400
    assert "revoked" in issue.data["detail"]


def test_assign_only_can_use_picker_and_accepted_queue_but_not_history():
    space = make_space("assignment-scope")
    other = make_space("assignment-foreign")
    actor = make_handout_member("assign-only-desk", space, actions=[rbac.Action.ASSIGN_BOX])
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    foreign = make_box(other)
    client = authenticated_client(actor)
    queue = client.get(reverse("hardware_requests:accepted-requests", args=[space.pk]))
    assert queue.status_code == 200
    assert [row["id"] for row in queue.data["results"]] == [request.pk]
    assert client.get(reverse("hardware_requests:request-history", args=[space.pk])).status_code == 403
    assert client.get(reverse("hardware_requests:accepted-requests", args=[other.pk])).status_code == 404

    picker = reverse("qr-containers")
    result = client.get(picker, {"makerspace_id": space.pk, "payload": box.code})
    assert result.status_code == 200, result.data
    assert [row["id"] for row in result.data["results"]] == [box.pk]
    assert not QrScanEvent.objects.exists()
    assert client.get(picker, {"makerspace_id": other.pk}).status_code == 404
    assert client.get(picker, {"makerspace_id": space.pk, "payload": foreign.code}).data["results"] == []

    assigned = client.post(assign_box_url(request), {"box_id": box.pk, "capture_source": "list"}, format="json")
    assert assigned.status_code == 200
    assert BoxScan.objects.get(request=request).capture_source == "list"


@pytest.mark.parametrize("asset_source", ["list", "manual", "camera"])
def test_return_provenance_verifies_actual_label_and_does_not_synthesize_scans(asset_source):
    space = make_space("handover-provenance")
    actor = make_member("provenance-desk", space)
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL)
    asset = make_asset(space, product)
    missing_asset = make_asset(space, product)
    qr = make_asset_qr(space, asset)
    missing_qr = make_asset_qr(space, missing_asset)
    request = make_accepted_request(space, product, 2)
    box = make_box(space)
    client = authenticated_client(actor)
    assert client.post(assign_box_url(request), {"box_code": box.code}, format="json").status_code == 200
    assert client.post(issue_url(request), {
        "evidence_id": make_issue_evidence(space, actor).pk,
        "asset_qr_payloads": [qr.payload, missing_qr.payload],
    }, format="json").status_code == 200

    returned = {"asset_id": asset.pk, "outcome": "returned", "capture_source": asset_source}
    if asset_source != "list":
        returned["qr_payload"] = missing_qr.payload
    body = {
        "evidence_id": make_return_evidence(space, actor).pk, "remark": "Desk witnessed the return",
        "box_id": box.pk, "capture_source": "list", "resolutions": [{
            "item_id": request.items.get().pk,
            "assets": [returned, {"asset_id": missing_asset.pk, "outcome": "missing"}],
        }],
    }
    endpoint = reverse("hardware_requests:request-return", args=[request.pk])
    if asset_source != "list":
        assert client.post(endpoint, body, format="json").status_code == 400
        returned["qr_payload"] = qr.payload
    response = client.post(endpoint, body, format="json")
    assert response.status_code == 200, response.data
    scans = list(QrScanEvent.objects.filter(
        request=request, context="return",
    ).values_list("target_id_at_scan", "capture_source"))
    assert scans == ([] if asset_source == "list" else [(asset.pk, asset_source)])
    assert not BoxScan.objects.filter(request=request, context="return").exists()
    event = AuditLog.objects.get(action="request.closed_with_issue", target_id=str(request.pk))
    assert event.meta["capture_source"] == "list" and event.meta["scan_id"] is None


def test_list_assignment_requires_label_confirmation_before_issue():
    space = make_space("handover-list-confirmation")
    actor = make_member("list-confirmation-desk", space)
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    client = authenticated_client(actor)
    assignment = client.post(assign_box_url(request), {"box_id": box.pk, "capture_source": "list"}, format="json")
    assert assignment.status_code == 200, assignment.data
    data = {
        "evidence_id": make_issue_evidence(space, actor).pk,
        "expected_box_id": box.pk, "expected_assignment_revision": assignment.data["assignment_revision"],
    }
    refused = client.post(issue_url(request), data, format="json")
    assert refused.status_code == 400 and "label" in refused.data["detail"]
    data.update(box_code=box.code, capture_source="camera")
    issued = client.post(issue_url(request), data, format="json")
    assert issued.status_code == 200, issued.data
    assert set(BoxScan.objects.filter(request=request).values_list("capture_source", flat=True)) == {"list", "camera"}
    assert BoxScan.objects.get(request=request, box=box, context="issue").capture_source == "camera"


def test_list_assignment_rejects_cached_issue_and_has_no_legacy_issue_scan():
    space = make_space("handover-legacy-list")
    actor = make_member("legacy-list-desk", space)
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    client = authenticated_client(actor)
    assignment = client.post(assign_box_url(request), {"box_id": box.pk, "capture_source": "list"}, format="json")
    assert assignment.status_code == 200, assignment.data

    evidence = make_issue_evidence(space, actor)
    issued = client.post(issue_url(request), {"evidence_id": evidence.pk, "remark": "Issued"}, format="json")
    assert issued.status_code == 400 and "label" in issued.data["detail"], issued.data
    request.refresh_from_db()
    assert (request.assigned_box_id, request.issue_evidence_id) == (box.pk, None)
    # This is the scan-existence check in the 1.0.0 issue workflow.
    assert not BoxScan.objects.filter(request=request, box=box, context="issue").exists()
    assert BoxScan.objects.get(request=request, box=box, context="assignment").capture_source == "list"


def test_list_assignment_cannot_reuse_an_old_physical_scan():
    space = make_space("handover-legacy-scan")
    actor = make_member("legacy-scan-desk", space)
    request = make_accepted_request(space, make_product(space), 1)
    scanned = make_box(space, "Scanned")
    selected = make_box(space, "Selected")
    client = authenticated_client(actor)
    assert client.post(assign_box_url(request), {"box_code": scanned.code}, format="json").status_code == 200
    assert client.post(
        assign_box_url(request), {"box_id": selected.pk, "capture_source": "list"}, format="json",
    ).status_code == 200
    refused = client.post(
        assign_box_url(request), {"box_id": scanned.pk, "capture_source": "list"}, format="json",
    )
    assert refused.status_code == 400 and "label" in refused.data["detail"], refused.data
    request.refresh_from_db()
    assert request.assigned_box_id == selected.pk

    assert client.post(assign_box_url(request), {"box_code": scanned.code}, format="json").status_code == 200
    issued = client.post(issue_url(request), {
        "evidence_id": make_issue_evidence(space, actor).pk,
    }, format="json")
    assert issued.status_code == 200, issued.data


@pytest.mark.parametrize("source", ["camera", "manual"])
def test_box_return_records_actual_container_label_source(source):
    space = make_space("handover-box-return-source")
    actor = make_member("box-return-source-desk", space)
    request = make_accepted_request(space, make_product(space), 1)
    box = make_box(space)
    client = authenticated_client(actor)
    assert client.post(assign_box_url(request), {"box_code": box.code}, format="json").status_code == 200
    assert client.post(issue_url(request), {
        "evidence_id": make_issue_evidence(space, actor).pk,
    }, format="json").status_code == 200

    response = client.post(reverse("hardware_requests:request-return", args=[request.pk]), {
        "evidence_id": make_return_evidence(space, actor).pk,
        "box_code": box.code, "capture_source": source, "remark": "Returned to desk",
        "resolutions": [{"item_id": request.items.get().pk, "returned": 1}],
    }, format="json")
    assert response.status_code == 200, response.data
    assert BoxScan.objects.get(request=request, context="return").capture_source == source

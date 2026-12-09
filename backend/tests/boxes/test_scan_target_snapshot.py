import pytest

from apps.boxes.models import QrCode, QrScanEvent
from apps.hardware_requests.timeline_service_requests import build_request_timeline
from tests.test_issue import (
    make_accepted_request,
    make_member,
    make_product,
    make_space,
)


@pytest.mark.django_db
def test_request_timeline_keeps_scan_target_after_label_moves():
    space = make_space("scan-target")
    actor = make_member("scan-actor", space)
    first = make_product(space, name="Original")
    second = make_product(space, name="Replacement")
    request = make_accepted_request(space, first, 1)
    label = QrCode.objects.create(makerspace=space, target_type="product", target_id=first.pk)
    scan = QrScanEvent.objects.create(
        makerspace=space, qr_code=label, request=request, actor=actor, context="issue",
    )

    label.target_id = second.pk
    label.save(update_fields=["target_id"])

    scan.refresh_from_db()
    assert (scan.target_type_at_scan, scan.target_id_at_scan) == ("product", first.pk)
    event, = (row for row in build_request_timeline(request)["events"] if row["kind"] == "qr_scan")
    assert event["detail"]["target_id"] == first.pk


@pytest.mark.django_db
def test_revoke_records_last_target_and_status():
    from apps.audit.models import AuditLog
    from apps.boxes.services import revoke_qr_code

    space = make_space("scan-revocation")
    actor = make_member("scan-revoker", space)
    product = make_product(space)
    label = QrCode.objects.create(makerspace=space, target_type="product", target_id=product.pk)

    revoke_qr_code(actor, label)

    event = AuditLog.objects.get(action="qr.revoked", target_id=str(label.pk))
    assert event.makerspace_id == space.pk and event.actor_id == actor.pk
    assert event.meta == {
        "target_type": "product", "target_id": product.pk,
        "before": {"status": "active"}, "after": {"status": "revoked"},
    }


@pytest.mark.django_db
def test_admin_qr_history_filters_by_scan_time_target_and_tenant():
    from django.urls import reverse

    from tests.test_issue import authenticated_client

    space = make_space("scan-admin-history")
    actor = make_member("scan-admin-user", space)
    first = make_product(space, name="Original")
    second = make_product(space, name="Replacement")
    label = QrCode.objects.create(makerspace=space, target_type="product", target_id=first.pk)
    original = QrScanEvent.objects.create(makerspace=space, qr_code=label, actor=actor, context="issue")
    label.target_id = second.pk
    label.save(update_fields=["target_id"])
    QrScanEvent.objects.create(makerspace=space, qr_code=label, actor=actor, context="return")

    client = authenticated_client(actor)

    def scans(product):
        response = client.get(reverse("admin-inventory-qr-history", args=[product.pk]))
        assert response.status_code == 200, response.data
        return response.data["scans"]

    assert [row["id"] for row in scans(first)] == [f"qr-{original.pk}"]
    assert [row["context"] for row in scans(second)] == ["return"]

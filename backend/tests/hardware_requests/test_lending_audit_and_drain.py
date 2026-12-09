from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest, ReturnEvent
from apps.hardware_requests.services_return_reminders import run_return_reminders
from tests.return_helpers import make_return_evidence
from tests.test_issue import (
    authenticated_client,
    issue_url,
    make_accepted_request,
    make_issue_evidence,
    make_member,
    make_product,
    make_space,
)
from tests.test_public_self_checkout import (
    checkout_payload,
    checkout_url,
    eligible_member,
    evidence_url,
    make_qr,
    member_client,
)
from tests.test_public_self_checkout import (
    return_url as public_return_url,
)
from tests.test_return_reminders import make_request

pytestmark = pytest.mark.django_db


def test_each_reviewed_partial_return_records_its_own_movement():
    space = make_space("reviewed-audit")
    actor = make_member("reviewed-auditor", space)
    product = make_product(space)
    request = make_accepted_request(space, product, 2)
    item = request.items.get()
    client = authenticated_client(actor)
    assert client.post(issue_url(request), {
        "evidence_id": make_issue_evidence(space, actor).pk,
    }, format="json").status_code == 200

    for before, action in [(2, "request.partially_returned"), (1, "request.returned")]:
        evidence = make_return_evidence(space, actor)
        response = client.post(f"/api/v1/admin/requests/{request.pk}/return", {
            "evidence_id": evidence.pk,
            "remark": "One counted unit returned",
            "resolutions": [{"item_id": item.pk, "returned": 1}],
        }, format="json")
        assert response.status_code == 200, response.data
        event = AuditLog.objects.get(action=action, target_id=str(request.pk))
        assert event.meta["return_event_id"] == ReturnEvent.objects.get(evidence=evidence).pk
        row, = event.meta["items"]
        assert (row["item_id"], row["returned"]) == (item.pk, 1)
        stock, = event.meta["stock"]
        assert stock["before"]["issued_quantity"] == before
        assert stock["after"]["issued_quantity"] == before - 1


def test_public_existing_loan_can_return_with_feature_disabled(settings, monkeypatch):
    settings.API_CLIENT_AUTH_REQUIRED = False
    space = make_space("public-drain")
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    user = eligible_member(space)
    product = make_product(space, public_self_checkout_enabled=True)
    qr = make_qr(space, product)
    client = member_client(user)
    issued = client.post(checkout_url(space), checkout_payload(space, user, qr.payload), format="json")
    assert issued.status_code == 201, issued.data
    issue = AuditLog.objects.get(action="public_tool.checked_out", makerspace=space)
    assert issue.meta["qr_ids"] == [qr.pk] and len(issue.meta["scan_ids"]) == 1
    assert issue.meta["items"][0]["delta_available"] == -1
    assert AuditLog.objects.filter(action="evidence.attached", target_id=str(issue.meta["evidence_id"])).exists()
    space.enabled_features = []
    space.enabled_modules = [name for name in space.enabled_modules if name != "membership"]
    space.save(update_fields=["enabled_features", "enabled_modules"])
    presence = client.post(f"/api/v1/public/{space.slug}/presence-sessions", {
        "duration_minutes": 60,
    }, format="json")
    assert presence.status_code == 201, presence.data
    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.presigned_upload",
        lambda key, mime: {"url": "https://storage.example.test/", "fields": {}},
    )
    photo = client.post(evidence_url(space), {
        "evidence_type": "return", "content_type": "image/jpeg",
    }, format="json")
    assert photo.status_code == 201, photo.data
    locks = []

    def capture(execute, sql, params, many, context):
        if "FOR UPDATE" in sql and 'FROM "hardware_requests_publictoolloan"' in sql:
            locks.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture):
        returned = client.post(public_return_url(space), {
            "payload": qr.payload, "remark": "Returned after checkout was disabled",
            "evidence_id": photo.data["evidence_id"],
        }, format="json")
    assert returned.status_code == 200, returned.data
    assert locks and all('FOR UPDATE OF "hardware_requests_publictoolloan"' in sql for sql in locks)
    event = AuditLog.objects.get(action="public_tool.returned", makerspace=space)
    assert event.meta["items"][0]["delta_available"] == 1
    assert event.meta["evidence_id"] == photo.data["evidence_id"]


def test_unroutable_reminder_does_not_starve_untried_request(monkeypatch):
    now = timezone.now()
    space = make_space("reminder-fairness")
    product = make_product(space)
    earlier = make_request(
        space, product, status=HardwareRequest.Status.ISSUED,
        contact_email="older@example.com", due_at=now - timedelta(days=2),
    )
    later = make_request(
        space, product, status=HardwareRequest.Status.ISSUED,
        contact_email="newer@example.com", due_at=now - timedelta(days=1),
    )
    monkeypatch.setattr(
        "apps.hardware_requests.services_return_reminders.notifications.notify_return_due",
        lambda request: request.pk == later.pk,
    )

    assert run_return_reminders(now=now, limit=1) == {"sent": 0, "skipped": 1}
    assert run_return_reminders(now=now + timedelta(minutes=1), limit=1) == {"sent": 1, "skipped": 0}
    assert AuditLog.objects.filter(action="request.return_reminder_released", target_id=str(earlier.pk)).exists()


def test_cancel_records_released_line_and_bucket_history():
    space = make_space("cancel-audit")
    actor = make_member("cancel-auditor", space)
    product = make_product(space)
    request = make_accepted_request(space, product, 2)
    item = request.items.get()
    response = authenticated_client(actor).post(
        f"/api/v1/admin/requests/{request.pk}/cancel", {"reason": "No longer needed"}, format="json",
    )
    assert response.status_code == 200, response.data
    entry = AuditLog.objects.get(action="request.cancelled", target_id=str(request.pk))
    assert entry.meta["items"] == [{"item_id": item.pk, "product_id": product.pk, "released": 2}]
    assert entry.meta["stock"][0]["before"]["reserved_quantity"] == 2
    assert entry.meta["stock"][0]["after"]["reserved_quantity"] == 0


def test_acceptance_audits_stock_and_refuses_restricted_pending_borrower():
    from apps.accounts.models import User

    space = make_space("review-reserve-audit")
    actor = make_member("review-reserve-auditor", space)
    product = make_product(space)
    borrower = User.objects.create_user(username="review-reserve-borrower")
    request = HardwareRequest.objects.create(
        makerspace=space, requester=borrower, requester_username=borrower.username,
    )
    item = request.items.create(product=product, requested_quantity=2)
    client = authenticated_client(actor)
    url = f"/api/v1/admin/requests/{request.pk}/accept"
    User.objects.filter(pk=borrower.pk).update(access_status=User.AccessStatus.RESTRICTED)
    assert client.post(url, {}, format="json").status_code == 403
    product.refresh_from_db()
    assert product.reserved_quantity == 0
    User.objects.filter(pk=borrower.pk).update(access_status=User.AccessStatus.ACTIVE)

    accepted = client.post(url, {}, format="json")

    assert accepted.status_code == 200, accepted.data
    entry = AuditLog.objects.get(action="request.accepted", target_id=str(request.pk))
    assert entry.meta["items"] == [{"item_id": item.pk, "product_id": product.pk, "reserved": 2}]
    stock, = entry.meta["stock"]
    assert stock["before"]["reserved_quantity"] == 0 and stock["after"]["reserved_quantity"] == 2


def test_public_evidence_row_rolls_back_when_audit_write_fails(settings, monkeypatch):
    from apps.evidence.models import EvidencePhoto

    settings.API_CLIENT_AUTH_REQUIRED = False
    space = make_space("public-presign-audit")
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    user = eligible_member(space)
    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.presigned_upload",
        lambda key, mime: {"url": "https://storage.example.test/", "fields": {}},
    )

    def fail(*args, **kwargs):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr("apps.hardware_requests.self_checkout_views.audit.record", fail)
    with pytest.raises(RuntimeError, match="audit store unavailable"):
        member_client(user).post(evidence_url(space), {
            "evidence_type": "issue", "content_type": "image/jpeg",
        }, format="json")

    assert not EvidencePhoto.objects.filter(makerspace=space).exists()


def test_direct_problem_return_audits_actual_movement_when_issue_feature_is_off(settings):
    from tests.test_admin_direct_loans import (
        issue_direct_product_loan,
        make_admin,
        return_body,
    )

    settings.API_CLIENT_AUTH_REQUIRED = False
    space = make_space("direct-drain")
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    actor = make_admin(space)
    client, loan, product = issue_direct_product_loan(space, actor)
    item = loan.request.items.get()
    issue = AuditLog.objects.get(action="admin_direct.checked_out", makerspace=space)
    assert issue.meta["delta_available"] == -1
    space.enabled_features = []
    space.save(update_fields=["enabled_features"])
    evidence = make_return_evidence(space, actor)

    response = client.post(
        f"/api/v1/admin/direct-loans/{loan.pk}/return",
        return_body(evidence, resolutions=[{"item_id": item.pk, "damaged": 1}]),
        format="json",
    )

    assert response.status_code == 200, response.data
    movement = AuditLog.objects.get(action="admin_direct.returned", makerspace=space)
    assert movement.target_id == str(product.pk)
    assert movement.meta["quantity"] == movement.meta["returned"] == 0
    assert movement.meta["delta_damaged"] == movement.meta["damaged"] == 1
    assert movement.meta["return_event_id"] == ReturnEvent.objects.get(evidence=evidence).pk


def test_individual_triage_records_asset_identity_and_transition(settings):
    from apps.inventory.models import InventoryAsset, TrackingMode
    from tests.test_problem_report_quarantine import _checkout_and_report, _triage
    from tests.test_public_self_checkout import make_asset_qr

    settings.API_CLIENT_AUTH_REQUIRED = False
    space = make_space("triage-audit")
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    user = eligible_member(space)
    product = make_product(
        space, tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=1,
        available_quantity=1, public_self_checkout_enabled=True,
    )
    asset = InventoryAsset.objects.create(
        makerspace=space, product=product, asset_tag="TRIAGE-1", public_self_checkout_enabled=True,
    )
    report = _checkout_and_report(space, user, make_asset_qr(space, asset))

    response = _triage(space, report, "damaged")

    assert response.status_code == 200, response.data
    event = AuditLog.objects.get(action="problem_report.triaged", target_id=str(report.pk))
    assert event.meta["movements"][0]["assets"] == [
        {"asset_id": asset.pk, "before": "maintenance", "after": "damaged"},
    ]

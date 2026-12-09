import pytest

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.hardware_requests.models import PublicProblemReport
from tests.handout_roles import make_handout_member
from tests.test_issue import authenticated_client, make_product, make_space
from tests.test_public_self_checkout import (
    checkout_payload,
    checkout_url,
    eligible_member,
    make_qr,
    member_client,
    return_payload,
    return_url,
)

pytestmark = pytest.mark.django_db


def _borrowing_space(slug, settings):
    settings.API_CLIENT_AUTH_REQUIRED = False
    space = make_space(slug)
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    user = eligible_member(space)
    return space, user, member_client(user)


def test_secondary_qr_return_audit_records_entire_checkout_batch(settings):
    space, user, client = _borrowing_space("qr-return-balances", settings)
    products = [
        make_product(space, name=name, public_self_checkout_enabled=True)
        for name in ("Driver", "Meter")
    ]
    labels = [make_qr(space, product) for product in products]
    body = checkout_payload(space, user, labels[0].payload)
    del body["payload"]
    body["qr_payloads"] = [label.payload for label in labels]
    checked_out = client.post(checkout_url(space), body, format="json")
    assert checked_out.status_code == 201, checked_out.data

    returned = client.post(return_url(space), return_payload(space, user, labels[1].payload), format="json")
    assert returned.status_code == 200, returned.data
    audit = AuditLog.objects.get(makerspace=space, action="public_tool.returned")
    assert audit.meta["qr_id"] == labels[1].pk
    assert audit.meta["qr_ids"] == [label.pk for label in labels]
    assert {row["product_id"] for row in audit.meta["items"]} == {product.pk for product in products}
    for row in audit.meta["items"]:
        assert row["before"]["issued_quantity"] == 1
        assert row["after"]["issued_quantity"] == 0


def test_two_reports_quarantining_one_product_settle_only_selected_lines(settings):
    space, user, client = _borrowing_space("report-owned-balances", settings)
    product = make_product(space, public_self_checkout_enabled=True, available_quantity=2, total_quantity=2)
    qr = make_qr(space, product)

    for _ in range(2):
        issue = client.post(checkout_url(space), checkout_payload(space, user, qr.payload), format="json")
        assert issue.status_code == 201, issue.data
        returned = client.post(
            return_url(space),
            return_payload(space, user, qr.payload, report_problem=True, problem_note="Bent"),
            format="json",
        )
        assert returned.status_code == 200, returned.data
    first, second = PublicProblemReport.objects.filter(makerspace=space).order_by("pk")
    space.enabled_modules = [module for module in space.enabled_modules if module != "reports"]
    space.save(update_fields=["enabled_modules"])
    editor = make_handout_member("triage-editor", space, actions=[rbac.Action.EDIT_INVENTORY])
    result = authenticated_client(editor).post(
        f"/api/v1/admin/makerspace/{space.pk}/problem-reports/{first.pk}/triage",
        {"outcome": "damaged", "note": "Verified at desk", "resolutions": [
            {"item_id": first.request.items.get().pk, "quantity": 1},
        ]}, format="json",
    )
    assert result.status_code == 200, result.data

    second.refresh_from_db()
    assert second.resolved_at is None and second.request.items.get().needs_fix_quantity == 1
    event = AuditLog.objects.get(action="problem_report.triaged", target_id=str(first.pk))
    movement, = event.meta["movements"]
    assert movement["from_quarantine"] == 1
    assert movement["before"]["needs_fix_quantity"] == 2 and movement["after"]["needs_fix_quantity"] == 1
    assert movement["after"]["damaged_quantity"] == 1

"""A broken-reject at handover changes stock, so it must leave an audit trail."""
from unittest.mock import Mock

import pytest

from apps.audit.models import AuditLog
from tests.test_handover_broken_reject import _ready_request
from tests.test_issue import authenticated_client, issue_url, make_issue_evidence, make_member, make_space

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("disposition", ["needs_fix", "remove"])
def test_quantity_reject_is_audited_and_listed_on_issue(monkeypatch, disposition):
    makerspace = make_space(f"reject-audit-{disposition}")
    admin = make_member(f"reject-audit-{disposition}-admin", makerspace)
    product, request = _ready_request(makerspace, admin, 3)
    evidence = make_issue_evidence(makerspace, admin)
    monkeypatch.setattr("apps.evidence.storage.object_exists", Mock(return_value=True))
    item = request.items.get()

    response = authenticated_client(admin).post(
        issue_url(request),
        {
            "evidence_id": evidence.id,
            "rejects": [{"item_id": item.id, "broken": 2, "disposition": disposition}],
        },
        format="json",
    )

    assert response.status_code == 200
    reject_log = AuditLog.objects.get(action="request.item_rejected_at_handover")
    assert reject_log.actor == admin
    assert reject_log.target_id == str(item.pk)
    assert reject_log.meta == {
        "request_id": request.pk,
        "product_id": product.pk,
        "quantity": 2,
        "disposition": disposition,
    }
    issued_log = AuditLog.objects.get(action="request.issued", target_id=str(request.pk))
    assert issued_log.meta["rejects"] == [
        {"item_id": item.pk, "product_id": product.pk, "quantity": 2, "disposition": disposition}
    ]


def test_issue_without_rejects_records_an_empty_reject_list(monkeypatch):
    makerspace = make_space("reject-audit-none")
    admin = make_member("reject-audit-none-admin", makerspace)
    _product, request = _ready_request(makerspace, admin, 1)
    evidence = make_issue_evidence(makerspace, admin)
    monkeypatch.setattr("apps.evidence.storage.object_exists", Mock(return_value=True))

    response = authenticated_client(admin).post(
        issue_url(request), {"evidence_id": evidence.id}, format="json"
    )

    assert response.status_code == 200
    assert not AuditLog.objects.filter(action="request.item_rejected_at_handover").exists()
    issued_log = AuditLog.objects.get(action="request.issued", target_id=str(request.pk))
    assert issued_log.meta["rejects"] == []

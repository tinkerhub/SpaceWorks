"""Triage records its outcome on the request line and closes a returned request with issue."""
import pytest

from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest
from tests.return_helpers import authenticated_client, make_member, make_product, make_space
from tests.test_problem_report_triage import _payload, _returned_report, _triage_url

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("outcome", "counter"),
    [("damaged", "damaged_quantity"), ("missing", "missing_quantity")],
)
def test_issue_outcome_moves_line_counter_and_closes_with_issue(outcome, counter):
    makerspace = make_space(f"triage-line-{outcome}")
    manager = make_member(f"triage-line-{outcome}-manager", makerspace)
    product = make_product(makerspace, total_quantity=2, available_quantity=2)
    report, item = _returned_report(makerspace, product, quantity=2)

    response = authenticated_client(manager).post(
        _triage_url(makerspace, report), _payload(outcome, item, quantity=1), format="json"
    )

    assert response.status_code == 200, response.data
    item.refresh_from_db()
    assert item.returned_quantity == 1
    assert getattr(item, counter) == 1
    assert item.returned_quantity + item.damaged_quantity + item.missing_quantity == item.issued_quantity
    request = report.request
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.CLOSED_WITH_ISSUE
    log = AuditLog.objects.get(action="request.closed_with_issue", target_id=str(request.pk))
    assert log.meta["previous_status"] == HardwareRequest.Status.RETURNED
    assert log.meta["outcome"] == outcome


@pytest.mark.parametrize("outcome", ["no_issue", "needs_fix"])
def test_non_issue_outcomes_keep_the_request_returned(outcome):
    makerspace = make_space(f"triage-line-keep-{outcome}")
    manager = make_member(f"triage-line-keep-{outcome}-manager", makerspace)
    product = make_product(makerspace, total_quantity=1, available_quantity=1)
    report, item = _returned_report(makerspace, product)
    payload = _payload(outcome, item) if outcome != "no_issue" else {"outcome": "no_issue"}

    response = authenticated_client(manager).post(_triage_url(makerspace, report), payload, format="json")

    assert response.status_code == 200, response.data
    item.refresh_from_db()
    assert (item.returned_quantity, item.damaged_quantity, item.missing_quantity) == (1, 0, 0)
    assert item.needs_fix_quantity == (1 if outcome == "needs_fix" else 0)
    report.request.refresh_from_db()
    assert report.request.status == HardwareRequest.Status.RETURNED
    assert not AuditLog.objects.filter(action="request.closed_with_issue").exists()

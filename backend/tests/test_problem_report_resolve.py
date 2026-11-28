"""The legacy resolve endpoint is triage with outcome no_issue, never a bare timestamp."""
import pytest

from apps.audit.models import AuditLog
from apps.hardware_requests.models import PublicProblemReport
from tests.return_helpers import authenticated_client, make_member
from tests.test_problem_report_quarantine import (  # noqa: F401  (fixture import)
    _checkout_and_report,
    _quantity_setup,
    no_api_client_auth,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_api_client_auth")]


def _resolve(makerspace, report, manager):
    return authenticated_client(manager).post(
        f"/api/v1/admin/makerspace/{makerspace.id}/problem-reports/{report.id}/resolve",
        {},
        format="json",
    )


def test_resolve_releases_quarantined_units_and_records_triage():
    makerspace, user, product, qr = _quantity_setup("resolve-release")
    report = _checkout_and_report(makerspace, user, qr)
    manager = make_member("resolve-release-manager", makerspace)

    response = _resolve(makerspace, report, manager)

    assert response.status_code == 200
    assert response.data == {"id": report.id, "resolved": True}
    report.refresh_from_db()
    assert report.outcome == PublicProblemReport.Outcome.NO_ISSUE
    assert report.resolved_by == manager
    product.refresh_from_db()
    assert (product.available_quantity, product.needs_fix_quantity) == (1, 0)
    assert AuditLog.objects.filter(action="problem_report.triaged", target_id=str(report.pk)).count() == 1


def test_resolve_is_idempotent_without_moving_stock_twice():
    makerspace, user, product, qr = _quantity_setup("resolve-twice")
    report = _checkout_and_report(makerspace, user, qr)
    manager = make_member("resolve-twice-manager", makerspace)

    first = _resolve(makerspace, report, manager)
    second = _resolve(makerspace, report, manager)

    assert (first.status_code, second.status_code) == (200, 200)
    product.refresh_from_db()
    assert (product.available_quantity, product.needs_fix_quantity) == (1, 0)
    assert AuditLog.objects.filter(action="problem_report.triaged").count() == 1

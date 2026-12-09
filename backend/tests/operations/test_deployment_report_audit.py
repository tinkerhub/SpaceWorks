import csv
import io

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.maintenance.models import MaintenanceLog
from tests.maintenance.helpers import make_machine_setup
from tests.operations.test_org_report_api import _client, _grant, _organization, _own, _url, _user
from tests.return_helpers import authenticated_client, make_product, make_space, make_user

pytestmark = pytest.mark.django_db


def test_deployment_summary_preserves_per_makerspace_total():
    one, two, hidden = (make_space(f"aggregate-summary-{slug}") for slug in ("one", "two", "hidden"))
    for space, count in [(one, 2), (two, 3), (hidden, 99)]:
        make_product(space, total_quantity=count, available_quantity=count)
    hidden.superadmin_access_enabled = False
    hidden.save(update_fields=["superadmin_access_enabled"])
    actor = make_user("aggregate-summary-admin", role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE)

    url = reverse("analytics-aggregate", args=["summary"])
    client = authenticated_client(actor)
    response = client.get(url)

    assert response.status_code == 200, response.data
    legacy = {
        "products": 2, "assets": 0, "active_loans": 0, "available_quantity": 5,
        "issued_quantity": 0, "damaged_quantity": 0, "missing_quantity": 0,
    }
    assert {key: response.data[key] for key in legacy} == legacy
    assert {row["makerspace_id"]: row["available_quantity"] for row in response.data["results"]} == {
        one.pk: 2, two.pk: 3,
    }
    limited = client.get(url, {"limit": 1})
    assert limited.status_code == 200, limited.data
    assert {key: limited.data[key] for key in legacy} == legacy
    assert len(limited.data["results"]) == 1


@pytest.mark.parametrize("module,report", [
    ("procurement", "procurement-performance"),
    ("maintenance", "maintenance-activity"),
    ("payments", "payment-reconciliation"),
])
def test_direct_aggregate_routes_keep_legacy_empty_report_shape(module, report):
    space = make_space(f"aggregate-off-{module}")
    space.enabled_modules = [key for key in space.enabled_modules if key != module]
    space.save(update_fields=["enabled_modules"])
    actor = make_user(f"aggregate-off-{module}-admin", role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE)
    client = authenticated_client(actor)
    preview = client.get(reverse("analytics-aggregate", args=[report]))
    assert preview.status_code == 200, preview.data
    assert preview.data["typed_rows"] == []
    assert preview.data["rows"][0][0] == "makerspace_id"
    exported = client.get(reverse("report-export-aggregate", args=[report]))
    assert exported.status_code == 200
    assert list(csv.reader(io.StringIO(exported.content.decode()))) == [preview.data["rows"][0]]


@pytest.mark.parametrize("report", ["maintenance-activity", "fablab-health"])
def test_organization_maintenance_keeps_legacy_totals_and_currency_breakdown(report):
    a, manager_a, a_machine, _ = make_machine_setup(f"cost-a-{report}")
    b, manager_b, b_machine, _ = make_machine_setup(f"cost-b-{report}")
    actor = _user(f"cost-org-{report}")
    org = _organization(f"cost-org-{report}")
    _grant(org, actor)
    _own(org, a, b)
    for machine, manager, currency, amount in [
        (a_machine, manager_a, "usd", "20.00"),
        (b_machine, manager_b, "inr", "30.00"),
        (b_machine, manager_b, "", "40.00"),
    ]:
        MaintenanceLog.objects.create(
            machine=machine, performed_by=manager, cost_currency=currency, cost=amount, summary="Service",
        )

    response = _client(actor).get(_url(org, report))

    assert response.status_code == 200, response.data
    total = response.data["total"]["rows"][0]
    assert {row["currency"]: row["total_cost"] for row in total["costs_by_currency"]} == {
        "usd": "20.00", "inr": "30.00",
    }
    assert total["unknown_currency_log_count"] == 1
    if report == "maintenance-activity":
        assert total["total_cost"] == "90.00"
        assert total["average_cost"] == "30.00"
    else:
        assert total["maintenance_total_cost"] == "90.00"

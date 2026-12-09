import pytest
from django.urls import reverse

from apps.accounts import rbac
from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.hardware_requests.models import PublicProblemReport
from apps.machines.models import Machine, MachineServiceRequest, MachineType, ServiceBucket, ServiceQueue
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.operations.views_dashboard_counts import build_dashboard
from tests.return_helpers import authenticated_client, make_product, make_space, make_user
from tests.test_problem_report_triage import _payload, _returned_report
from tests.test_reports_ledger import _request_loan

pytestmark = pytest.mark.django_db


def _staff(space, username, *actions):
    user = make_user(username, access_status=User.AccessStatus.ACTIVE)
    role = MakerspaceRole.objects.create(
        makerspace=space, name=username, slug=username, granted_actions=list(actions),
    )
    MakerspaceMembership.objects.create(
        user=user, makerspace=space, role=MakerspaceMembership.Role.CUSTOM, assigned_role=role,
    )
    return user


@pytest.mark.parametrize("param", ["makerspace", "makerspace_id"])
def test_aggregate_ledger_list_and_export_use_the_same_admitted_tenant(param):
    home = Makerspace.objects.create(
        name="Ledger home", slug="round2-ledger-home", frontend_domain="ledger-home.example.test",
        frontend_domain_status=Makerspace.DomainStatus.VERIFIED,
    )
    other = make_space("round2-ledger-other")
    actor = make_user("round2-ledger-super", role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE)
    _request_loan(home, make_product(home, name="Scope home tool"), "round2-ledger-home-borrower")
    _request_loan(other, make_product(other, name="Scope foreign tool"), "round2-ledger-other-borrower")
    client = authenticated_client(actor)
    origin = {"HTTP_ORIGIN": f"https://{home.frontend_domain}"}

    listing = client.get(reverse("ledger-aggregate"), {param: home.pk}, **origin)
    assert listing.status_code == 200, listing.data
    assert [row["makerspace_id"] for row in listing.data["results"]] == [home.pk]
    export = client.get(reverse("ledger-export-aggregate"), {param: home.pk}, **origin)
    assert export.status_code == 200
    assert b"Scope home tool" in export.content
    assert b"Scope foreign tool" not in export.content
    for route in ("ledger-aggregate", "ledger-export-aggregate"):
        assert client.get(reverse(route), {param: other.pk}, **origin).status_code == 403
        assert client.get(reverse(route), {"makerspace": home.pk, "makerspace_id": other.pk}).status_code == 400


def test_problem_report_list_and_settlement_need_edit_inventory_and_work_without_reports():
    home = make_space("round2-triage-home")
    home.enabled_modules = [module for module in home.enabled_modules if module != "reports"]
    home.save(update_fields=["enabled_modules"])
    other = make_space("round2-triage-other")
    actor = _staff(home, "round2-triage-editor", rbac.Action.EDIT_INVENTORY)
    reader = _staff(home, "round2-triage-reader", rbac.Action.VIEW_INVENTORY, rbac.Action.VIEW_AUDIT)
    assert not rbac.can(actor, rbac.Action.VIEW_AUDIT, home.pk)
    product = make_product(home, total_quantity=2, available_quantity=0, needs_fix_quantity=2)
    report, item = _returned_report(home, product)
    item.needs_fix_quantity = 1
    item.save(update_fields=["needs_fix_quantity"])
    borrower = make_user("round2-triage-borrower-2", access_status=User.AccessStatus.ACTIVE)
    next_report, next_item = _returned_report(home, product, requester=borrower)
    next_item.needs_fix_quantity = 1
    next_item.save(update_fields=["needs_fix_quantity"])
    foreign_report, _ = _returned_report(other, make_product(other))
    listing = reverse("problem-report-list", args=[home.pk])
    triage = reverse("problem-report-triage", args=[home.pk, report.pk])
    client = authenticated_client(actor)

    assert authenticated_client(reader).get(listing).status_code == 403
    assert authenticated_client(reader).post(triage, _payload("damaged", item), format="json").status_code == 403
    assert client.get(reverse("problem-report-list", args=[other.pk])).status_code == 404
    foreign_url = reverse("problem-report-triage", args=[home.pk, foreign_report.pk])
    assert client.post(foreign_url, _payload("damaged", item), format="json").status_code == 404
    response = client.get(listing)
    assert response.status_code == 200, response.data
    assert [row["id"] for row in response.data["results"]] == [report.pk, next_report.pk]
    assert [row["id"] for row in response.data["results"][0]["items"]] == [item.pk]

    result = client.post(triage, _payload("damaged", item), format="json")
    assert result.status_code == 200, result.data
    product.refresh_from_db()
    assert (product.needs_fix_quantity, product.damaged_quantity) == (1, 1)
    event = AuditLog.objects.get(action="problem_report.triaged", target_id=str(report.pk))
    assert event.actor_id == actor.pk and event.makerspace_id == home.pk
    movement = event.meta["movements"][0]
    assert movement["before"]["needs_fix_quantity"] == 2
    assert movement["after"]["needs_fix_quantity"] == 1
    assert movement["after"]["damaged_quantity"] == 1
    result = client.post(reverse("problem-report-resolve", args=[home.pk, next_report.pk]), {}, format="json")
    assert result.status_code == 200, result.data
    assert not client.get(listing).data["results"]
    product.refresh_from_db()
    assert (product.available_quantity, product.needs_fix_quantity, product.damaged_quantity) == (1, 0, 1)
    assert PublicProblemReport.objects.get(pk=foreign_report.pk).resolved_at is None


def test_print_dashboard_scope_uses_assignment_and_retains_direct_collection():
    space = make_space("round2-dashboard")
    space.enabled_modules = sorted(set(space.enabled_modules) | {"machines", "printing"})
    space.save(update_fields=["enabled_modules"])
    printer = MachineType.objects.get(makerspace__isnull=True, slug="3d_printer")
    laser = MachineType.objects.create(makerspace=space, slug="dashboard-laser", name="Laser")
    first = Machine.objects.create(makerspace=space, machine_type=printer, name="Scoped printer")
    second = Machine.objects.create(makerspace=space, machine_type=printer, name="Other printer")
    non_printer = Machine.objects.create(makerspace=space, machine_type=laser, name="Assigned laser")
    intake = ServiceQueue.objects.create(makerspace=space, machine_type=printer, name="Printer queue")
    requester = make_user("round2-dashboard-requester", access_status=User.AccessStatus.ACTIVE)
    statuses = MachineServiceRequest.Status
    for index, (status, machine) in enumerate((
        (statuses.PENDING, first), (statuses.PENDING, second),
        (statuses.IN_PROGRESS, first), (statuses.IN_PROGRESS, second),
        (statuses.COMPLETED, first), (statuses.COMPLETED, second),
        (statuses.COMPLETED, non_printer),
    )):
        MachineServiceRequest.objects.create(
            makerspace=space, requester=requester, status=status, queue=intake,
            assigned_machine=machine, title=f"Request {index}",
        )
    # A role granted this exact printer and the intake path through its bucket must
    # not gain the job after it is assigned to a different printer.
    bucket = ServiceBucket.objects.create(machine=first, name="Scoped intake")
    MachineServiceRequest.objects.create(
        makerspace=space, requester=requester, status=statuses.PENDING,
        bucket=bucket, assigned_machine=second, title="Other printer through scoped intake",
    )
    scope = (set(), {first.pk})
    scoped = build_dashboard(space, machine_scope=scope, machine_only=True)
    collecting = build_dashboard(space, machine_scope=scope, machine_only=True, direct_collect=True)
    assert (scoped["pending_prints"], scoped["active_prints"], scoped["prints_awaiting_collection"]) == (1, 1, 1)
    assert (collecting["pending_prints"], collecting["active_prints"], collecting["prints_awaiting_collection"]) == (1, 1, 2)

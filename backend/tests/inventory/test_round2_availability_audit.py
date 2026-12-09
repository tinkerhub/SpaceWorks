import pytest
from django.db import transaction

from apps.accounts.models import User
from apps.hardware_requests.models import HardwareRequest
from apps.inventory import availability
from tests.return_helpers import make_member, make_product, make_space, make_user
from tests.test_problem_report_triage import _returned_report

pytestmark = pytest.mark.django_db


def test_reviewed_bucket_services_capture_locked_deltas_without_changing_return_values():
    space = make_space("round2-review-balances")
    borrower = make_user("round2-review-borrower", access_status=User.AccessStatus.ACTIVE)
    product = make_product(space)
    request = HardwareRequest.objects.create(makerspace=space, requester=borrower)
    first = request.items.create(product=product, requested_quantity=2, accepted_quantity=2)
    second = request.items.create(product=product, requested_quantity=1, accepted_quantity=1)
    accepted, issued, returned = [], [], []

    with transaction.atomic():
        assert availability.reserve_for_request(request, balance_deltas=accepted) is None
        assert availability.issue_items(
            request, issue_quantities={first.pk: 1, second.pk: 1}, balance_deltas=issued,
        ) == {first.pk: 1, second.pk: 0}
        assert availability.return_items(
            request,
            [
                {"item": first, "returned": 1, "damaged": 0, "missing": 0},
                {"item": second, "returned": 0, "damaged": 1, "missing": 0},
            ],
            balance_deltas=returned,
        ) is None

    assert [change["product_id"] for change in accepted + issued + returned] == [product.pk] * 3
    assert accepted[0]["before"]["available_quantity"] == 10
    assert accepted[0]["after"]["reserved_quantity"] == 3
    assert issued[0]["before"] == accepted[0]["after"]
    assert issued[0]["after"]["issued_quantity"] == 2
    assert returned[0]["before"] == issued[0]["after"]
    assert returned[0]["after"]["available_quantity"] == 9
    assert returned[0]["after"]["issued_quantity"] == 0
    assert returned[0]["after"]["damaged_quantity"] == 1


def test_manual_shelf_action_can_move_only_unallocated_units():
    space = make_space("round2-quarantine-escrow")
    actor = make_member("round2-quarantine-manager", space)
    product = make_product(space, total_quantity=3, available_quantity=0, needs_fix_quantity=3)
    _, item = _returned_report(space, product, quantity=2)
    item.needs_fix_quantity = 2
    item.save(update_fields=["needs_fix_quantity"])

    with transaction.atomic():
        availability.scrap_from_needs_fix(product, 1, actor=actor)
    with pytest.raises(availability.InsufficientStock, match="Triage"), transaction.atomic():
        availability.repair_from_needs_fix(product, 1, actor=actor)
    product.refresh_from_db()
    assert (product.available_quantity, product.needs_fix_quantity, product.total_quantity) == (0, 2, 2)


def test_legacy_short_shelf_does_not_pay_one_open_report_with_the_other_holds():
    space = make_space("round2-quarantine-shortfall")
    actor = make_member("round2-quarantine-shortfall-manager", space)
    product = make_product(space, total_quantity=1, available_quantity=0, needs_fix_quantity=1)
    first, first_item = _returned_report(space, product)
    second_borrower = make_user("round2-quarantine-shortfall-borrower", access_status=User.AccessStatus.ACTIVE)
    second, second_item = _returned_report(space, product, requester=second_borrower)
    for item in (first_item, second_item):
        item.needs_fix_quantity = 1
        item.save(update_fields=["needs_fix_quantity"])

    for report, item in ((first, first_item), (second, second_item)):
        with pytest.raises(availability.InsufficientStock, match="Reconcile the shelf"), transaction.atomic():
            availability.settle_report_quantity(item, report, outcome="damaged", quantity=1, actor=actor)
    product.refresh_from_db()
    assert (product.needs_fix_quantity, product.damaged_quantity) == (1, 0)


def test_legacy_single_report_with_an_empty_shelf_leaves_healthy_stock_in_place():
    space = make_space("round2-quarantine-legacy")
    actor = make_member("round2-quarantine-legacy-manager", space)
    product = make_product(space, total_quantity=1, available_quantity=1, needs_fix_quantity=0)
    report, item = _returned_report(space, product)
    item.needs_fix_quantity = 1
    item.save(update_fields=["needs_fix_quantity"])

    with transaction.atomic():
        balances = availability.settle_report_quantity(item, report, outcome="damaged", quantity=1, actor=actor)

    assert balances["from_quarantine"] == balances["from_available"] == 0
    assert balances["before"] == balances["after"]
    assert balances["after"]["available_quantity"] == 1

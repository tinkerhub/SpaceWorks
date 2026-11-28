"""The no-reservation stock paths -- staff direct handout and member self-checkout with its
problem-report triage -- interleaved with staff edits, keeping the invariant throughout."""

import pytest

from apps.hardware_requests.models import PublicProblemReport, PublicToolLoan
from apps.inventory.models import InventoryAsset, TrackingMode
from tests.inventory_edit_flows.helpers import (
    API,
    adjust,
    assert_invariant,
    convert_to_quantity,
    convert_to_units,
    direct_loan,
    direct_return,
    make_machine_manager,
    make_plain_member,
    quantity_product,
    retire_unit,
    shelf,
    state,
    unit_fix,
    unit_product,
    unit_qr,
    units,
)
from tests.return_helpers import authenticated_client, make_member, make_space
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
A = InventoryAsset.Status


def check(product, **expected):
    current = assert_invariant(product)
    for field, value in expected.items():
        assert current[f"{field}_quantity"] == value, (field, current)


def unchanged(product, call, *codes):
    before = state(product)
    response = call()
    assert response.status_code in codes, response.data
    assert state(product) == before


# --- direct handout ----------------------------------------------------------------

def test_direct_handout_and_damaged_return_with_edits_in_between():
    space = make_space("direct-flow")
    manager = make_member("direct-flow-sm", space)
    product = quantity_product(space, name="Heat gun", total=4)

    issued = direct_loan(manager, space, items=[{"product_id": product.pk, "quantity": 2}])
    assert issued.status_code == 201, issued.data
    check(product, total=4, available=2, issued=2, reserved=0)

    unchanged(product, lambda: convert_to_units(manager, product), 409)
    unchanged(product, lambda: adjust(manager, product, delta_available=-3), 400)
    unchanged(product, lambda: shelf(manager, product, "shelve", 3), 400)
    assert adjust(manager, product, delta_available=-2, reason="Two sold off").status_code == 200
    check(product, total=2, available=0, issued=2)

    loan = PublicToolLoan.objects.get()
    item = loan.request.items.get()
    returned = direct_return(manager, loan, [{"item_id": item.pk, "returned": 1, "damaged": 1}])
    assert returned.status_code == 200, returned.data
    check(product, total=2, available=1, issued=0, damaged=1)
    assert convert_to_units(manager, product).status_code == 200
    check(product, total=2, available=1, damaged=1)


@pytest.mark.parametrize("kind", ["machine_manager", "member"])
def test_roles_without_handout_authority_cannot_hand_stock_out(kind):
    space = make_space("direct-deny")
    user = make_machine_manager("direct-deny-mm", space) if kind == "machine_manager" else (
        make_plain_member("direct-deny-member", space)
    )
    product = quantity_product(space, name="Heat gun", total=3)

    unchanged(product, lambda: direct_loan(user, space, items=[{"product_id": product.pk, "quantity": 1}]), 403, 404)
    assert not PublicToolLoan.objects.exists()


def test_a_unit_lent_by_direct_handout_cannot_be_retired_shelved_or_converted_until_back():
    space = make_space("direct-unit")
    manager = make_member("direct-unit-sm", space)
    product = unit_product(space, count=2)
    lent = units(product)[0]
    assert direct_loan(manager, space, qr_payloads=[unit_qr(lent).payload]).status_code == 201
    check(product, total=2, available=1, issued=1)

    unchanged(product, lambda: retire_unit(manager, lent), 409)
    unchanged(product, lambda: unit_fix(manager, lent, "shelve"), 400)
    unchanged(product, lambda: convert_to_quantity(manager, product), 409)
    # The other unit is free to edit.
    assert retire_unit(manager, units(product, A.AVAILABLE)[0]).status_code == 200
    check(product, total=1, available=0, issued=1)

    loan = PublicToolLoan.objects.get()
    item = loan.request.items.get()
    back = direct_return(manager, loan, [{"item_id": item.pk, "returned": 1,
                                          "assets": [{"asset_id": lent.pk, "outcome": "returned"}]}],
                         qr_payload=unit_qr(lent).payload)
    assert back.status_code == 200, back.data
    check(product, total=1, available=1, issued=0)
    assert convert_to_quantity(manager, product).status_code == 200
    check(product, total=1, available=1)


# --- self-checkout + problem report triage ------------------------------------------

def _triage(manager, space, report, outcome, quantity=1):
    item = report.request.items.get()
    body = {"outcome": outcome, "note": "Checked at the bench.", "resolutions": []}
    if outcome != "no_issue":
        body["resolutions"] = [{"item_id": item.pk, "quantity": quantity}]
    return authenticated_client(manager).post(
        f"{API}/makerspace/{space.pk}/problem-reports/{report.pk}/triage", body, format="json",
    )


def _checkout(space, member, qr):
    response = member_client(member).post(checkout_url(space), checkout_payload(space, member, qr.payload),
                                          format="json")
    assert response.status_code == 201, response.data


def _return_with_problem(space, member, qr):
    response = member_client(member).post(
        return_url(space),
        return_payload(space, member, qr.payload, report_problem=True, problem_note="Trigger sticks."),
        format="json",
    )
    assert response.status_code == 200, response.data
    return PublicProblemReport.objects.get()


def test_self_checkout_problem_return_triage_and_repair_keep_the_invariant():
    space = make_space("self-flow")
    manager = make_member("self-flow-sm", space)
    member = eligible_member(space, username="self-flow-member")
    product = quantity_product(space, name="Glue gun", total=2, public_self_checkout_enabled=True)
    qr = make_qr(space, product)

    _checkout(space, member, qr)
    check(product, total=2, available=1, issued=1)
    unchanged(product, lambda: convert_to_units(manager, product), 409)
    unchanged(product, lambda: adjust(manager, product, delta_available=-2), 400)

    report = _return_with_problem(space, member, qr)
    check(product, total=2, available=1, issued=0, needs_fix=1)

    triaged = _triage(manager, space, report, "needs_fix")
    assert triaged.status_code == 200, triaged.data
    check(product, total=2, available=1, needs_fix=1)
    assert shelf(manager, product, "repair", 1).status_code == 200
    check(product, total=2, available=2, needs_fix=0)


def test_self_checkout_unit_problem_is_triaged_damaged_then_repaired_per_unit():
    space = make_space("self-unit")
    manager = make_member("self-unit-sm", space)
    member = eligible_member(space, username="self-unit-member")
    product = unit_product(space, count=1, name="Jigsaw")
    product.public_self_checkout_enabled = True
    product.save(update_fields=["public_self_checkout_enabled"])
    tool = units(product)[0]
    tool.public_self_checkout_enabled = True
    tool.save(update_fields=["public_self_checkout_enabled"])
    qr = unit_qr(tool)

    _checkout(space, member, qr)
    check(product, total=1, issued=1)
    unchanged(product, lambda: retire_unit(manager, tool), 409)

    report = _return_with_problem(space, member, qr)
    check(product, total=1, needs_fix=1)
    assert _triage(manager, space, report, "damaged").status_code == 200
    check(product, total=1, damaged=1, needs_fix=0)
    assert unit_fix(manager, tool, "shelve").status_code == 200
    assert unit_fix(manager, tool, "repair").status_code == 200
    check(product, total=1, available=1)


@pytest.mark.parametrize("outcome", ["no_issue", "damaged", "needs_fix", "missing"])
def test_converting_is_refused_while_a_report_awaits_triage_and_allowed_once_triaged(outcome):
    space = make_space(f"self-conv-{outcome.replace('_', '-')}")
    manager = make_member(f"self-conv-{outcome}-sm", space)
    member = eligible_member(space, username=f"self-conv-{outcome}-member")
    product = quantity_product(space, name="Router", total=2, public_self_checkout_enabled=True)
    qr = make_qr(space, product)
    _checkout(space, member, qr)
    report = _return_with_problem(space, member, qr)
    check(product, total=2, available=1, needs_fix=1)

    # Triage settles the report on the backing the units came back on; converting first
    # would leave it nothing to move, so the conversion waits for triage.
    before = state(product)
    refused = convert_to_units(manager, product)
    assert refused.status_code == 409, refused.data
    assert refused.data["code"] == "tracking_mode_locked"
    assert "triage" in str(refused.data).lower()
    assert state(product) == before
    assert not units(product)

    triaged = _triage(manager, space, report, outcome)
    assert triaged.status_code == 200, triaged.data
    expected = {
        "no_issue": {"available": 2},
        "damaged": {"available": 1, "damaged": 1},
        "needs_fix": {"available": 1, "needs_fix": 1},
        "missing": {"available": 1, "lost": 1},
    }[outcome]
    check(product, total=2, **expected)

    converted = convert_to_units(manager, product)
    assert converted.status_code == 200, converted.data
    product.refresh_from_db()
    assert product.tracking_mode == TrackingMode.INDIVIDUAL
    check(product, total=2, **expected)


def test_converting_back_to_quantity_is_refused_while_a_unit_report_awaits_triage():
    space = make_space("self-conv-back")
    manager = make_member("self-conv-back-sm", space)
    member = eligible_member(space, username="self-conv-back-member")
    product = unit_product(space, count=1, name="Heat gun")
    product.public_self_checkout_enabled = True
    product.save(update_fields=["public_self_checkout_enabled"])
    tool = units(product)[0]
    tool.public_self_checkout_enabled = True
    tool.save(update_fields=["public_self_checkout_enabled"])
    qr = unit_qr(tool)
    _checkout(space, member, qr)
    report = _return_with_problem(space, member, qr)

    unchanged(product, lambda: convert_to_quantity(manager, product), 409)

    assert _triage(manager, space, report, "damaged").status_code == 200
    check(product, total=1, damaged=1, needs_fix=0)
    assert convert_to_quantity(manager, product).status_code == 200
    check(product, total=1, damaged=1)

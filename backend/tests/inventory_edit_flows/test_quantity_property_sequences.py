"""Property-style check of the quantity buckets: random sequences of real endpoint calls
on one quantity item, asserting after EVERY step that

* the bucket invariant holds (total == sum of buckets, nothing negative),
* a refused call (any 4xx) changed nothing, and
* the buckets agree with the request ledger: reserved == accepted-but-unissued units of
  ACCEPTED requests, issued == units still out on ISSUED/PARTIALLY_RETURNED requests.

Seeded, so a failure replays exactly.
"""

import random

import pytest

from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from tests.inventory_edit_flows.helpers import (
    accept,
    adjust,
    assert_invariant,
    counts,
    issue,
    pending_request,
    quantity_product,
    return_request,
    shelf,
)
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db
S = HardwareRequest.Status


def _ledger_matches(product):
    current = counts(product)
    items = HardwareRequestItem.objects.filter(product=product)
    reserved = sum(item.accepted_quantity for item in items.filter(request__status=S.ACCEPTED))
    out = sum(
        item.issued_quantity - item.returned_quantity - item.damaged_quantity - item.missing_quantity
        for item in items.filter(request__status__in=(S.ISSUED, S.PARTIALLY_RETURNED))
    )
    assert current["reserved_quantity"] == reserved, (current, reserved)
    assert current["issued_quantity"] == out, (current, out)


def _with_status(product, *statuses):
    return list(
        HardwareRequest.objects.filter(items__product=product, status__in=statuses).order_by("pk")
    )


def _step(rng, manager, space, product, op=None):
    """Run one random operation (or the given one); returns (name, response or None)."""
    op = op or rng.choice(["adjust", "stale_adjust", "shelve", "repair", "scrap", "request", "issue", "return", "cancel"])
    current = counts(product)
    if op in ("adjust", "stale_adjust"):
        deltas = {f"delta_{b}": rng.randint(-3, 3) for b in ("available", "damaged", "lost")}
        if not any(deltas.values()):
            deltas["delta_available"] = 1
        shift = 1 if op == "stale_adjust" else 0
        expected = {
            "expected_available": current["available_quantity"] + shift,
            "expected_damaged": current["damaged_quantity"],
            "expected_lost": current["lost_quantity"],
        }
        return op, adjust(manager, product, **deltas, **expected)
    if op in ("shelve", "repair", "scrap"):
        return op, shelf(manager, product, op, rng.randint(1, 3))
    if op == "request":
        wanted = rng.randint(1, 3)
        request, item = pending_request(space, product, wanted)
        return op, accept(manager, request, item, rng.randint(1, wanted))
    if op == "issue":
        accepted = _with_status(product, S.ACCEPTED)
        return op, issue(manager, rng.choice(accepted)) if accepted else None
    if op == "cancel":
        accepted = _with_status(product, S.ACCEPTED)
        if not accepted:
            return op, None
        return op, authenticated_client(manager).post(
            f"/api/v1/admin/requests/{rng.choice(accepted).pk}/cancel", {"reason": "Changed plans."}, format="json",
        )
    out = _with_status(product, S.ISSUED, S.PARTIALLY_RETURNED)
    if not out:
        return op, None
    request = rng.choice(out)
    item = request.items.get()
    remaining = item.issued_quantity - item.returned_quantity - item.damaged_quantity - item.missing_quantity
    total = rng.randint(1, remaining)
    damaged = rng.randint(0, total)
    missing = rng.randint(0, total - damaged)
    resolution = {"item_id": item.pk, "returned": total - damaged - missing, "damaged": damaged, "missing": missing}
    return op, return_request(manager, request, [resolution])


@pytest.mark.parametrize("seed", [11, 29, 47])
def test_random_quantity_sequences_keep_buckets_and_ledger_in_step(seed):
    rng = random.Random(seed)
    space = make_space(f"prop-seq-{seed}")
    manager = make_member(f"prop-seq-{seed}-sm", space)
    product = quantity_product(space, name="Property PSU", total=6)
    applied = set()

    for step in range(30):
        before = counts(product)
        # Open with a request and an adjust so every seed exercises both paths, then go random.
        op, response = _step(rng, manager, space, product, ("request", "adjust")[step] if step < 2 else None)
        context = (seed, step, op, getattr(response, "status_code", None), getattr(response, "data", None))
        if response is not None and response.status_code >= 400:
            assert counts(product) == before, context
        elif response is not None:
            assert response.status_code == 200, context
            applied.add(op)
        if op == "stale_adjust":
            assert response.status_code == 409, context
        assert_invariant(product)
        _ledger_matches(product)

    # The sequence must have exercised real movement, not just refusals.
    assert {"adjust", "request"} <= applied, applied


def test_a_stale_or_repeated_set_available_is_refused_without_writing():
    space = make_space("prop-stale-set")
    manager = make_member("prop-stale-set-sm", space)
    product = quantity_product(space, name="Scope probe", total=5)

    # "Set available 3" from a screen showing 5 becomes delta -2 with expected 5.
    body = {"delta_available": -2, "expected_available": 5}
    first = adjust(manager, product, **body)
    assert first.status_code == 200, first.data
    assert counts(product)["available_quantity"] == 3

    # The same submit again (double click, retry) must not take two more.
    again = adjust(manager, product, **body)
    assert again.status_code == 409, again.data
    assert again.data["code"] == "stale_count"
    assert counts(product)["available_quantity"] == 3
    assert_invariant(product)


@pytest.mark.parametrize("delta", [1_000_001, -1_000_001, 2**31])
def test_out_of_range_deltas_are_a_400_not_a_database_error(delta):
    space = make_space(f"prop-range-{abs(delta) % 97}")
    manager = make_member(f"prop-range-{abs(delta) % 97}-sm", space)
    product = quantity_product(space, name="Resistor reel", total=5)
    before = counts(product)

    response = adjust(manager, product, delta_available=delta)

    assert response.status_code == 400, response.data
    assert counts(product) == before

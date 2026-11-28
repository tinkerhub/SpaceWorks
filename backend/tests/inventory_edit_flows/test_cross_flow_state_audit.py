"""Cross-flow state audit: what every read surface and write path does with an item
that was marked broken or archived.

Archiving never moves a bucket, so each surface must apply the same visibility rule:
staff counters and lists that describe the lending catalogue drop archived items, and
no path may quietly put stock into an item no list shows.
"""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.inventory.models import InventoryProduct
from apps.procurement.models import ToBuyItem
from tests.inventory_edit_flows.helpers import (
    API,
    adjust,
    assert_invariant,
    make_inventory_manager,
    patch_product,
    quantity_product,
    retire_unit,
    state,
    unit_product,
    units,
)
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


def _dashboard(user, space):
    response = authenticated_client(user).get(f"{API}/makerspace/{space.pk}/dashboard")
    assert response.status_code == 200, response.data
    return response.data


def _active_ids(user, space):
    response = authenticated_client(user).get(
        f"{API}/makerspace/{space.pk}/inventory?page_size=1000&archived=false"
    )
    assert response.status_code == 200, response.data
    return {row["id"] for row in response.data["results"]}


def _public_ids(space):
    response = APIClient().get(reverse("public-inventory", kwargs={"makerspace_slug": space.slug}))
    assert response.status_code == 200, response.data
    return {row["id"] for row in response.data["results"]}


def test_marking_the_last_unit_broken_then_archiving_updates_every_count():
    space = make_space("audit-broken-archive")
    manager = make_inventory_manager("audit-broken-archive-im", space)
    product = quantity_product(space, name="Bench multimeter", total=1)
    assert _dashboard(manager, space)["low_stock"] == 0

    broken = adjust(manager, product, reason="Dropped", delta_available=-1, delta_damaged=1)

    assert broken.status_code == 200, broken.data
    assert assert_invariant(product)["damaged_quantity"] == 1
    assert _dashboard(manager, space)["low_stock"] == 1
    assert product.pk in _active_ids(manager, space)

    assert patch_product(manager, product, {"is_archived": True}).status_code == 200

    # An archived item is out of the catalogue the "Out of stock" tile links to.
    assert _dashboard(manager, space)["low_stock"] == 0
    assert product.pk not in _active_ids(manager, space)
    assert product.pk not in _public_ids(space)
    assert assert_invariant(product)["damaged_quantity"] == 1

    assert patch_product(manager, product, {"is_archived": False}).status_code == 200
    assert _dashboard(manager, space)["low_stock"] == 1
    assert product.pk in _public_ids(space)


def _received(space, quantity):
    return ToBuyItem.objects.create(
        makerspace=space, kind=ToBuyItem.Kind.HARDWARE, name="Ordered stock",
        quantity=quantity, status=ToBuyItem.Status.RECEIVED,
    )


def test_receiving_stock_into_an_archived_item_is_refused():
    space = make_space("audit-proc-archived")
    manager = make_inventory_manager("audit-proc-archived-im", space)
    product = quantity_product(space, name="Jumper kit", total=2)
    assert patch_product(manager, product, {"is_archived": True}).status_code == 200
    item = _received(space, 3)
    before = state(product)

    refused = authenticated_client(manager).post(
        f"/api/v1/procurement/to-buy/{item.pk}/move-to-inventory",
        {"mode": "topup", "product_id": product.pk, "quantity": 3},
        format="json",
    )

    assert refused.status_code == 400, refused.data
    assert "archived" in str(refused.data["product_id"]).lower()
    assert state(product) == before
    item.refresh_from_db()
    assert item.moved_to_inventory_at is None and item.resulting_product_id is None


def test_unarchiving_counts_the_items_units_against_the_asset_quota(monkeypatch):
    # Managed limits only (they are dormant on a self-host), as in test_quota_and_control_bounds.
    from apps.makerspaces import limits
    monkeypatch.setattr(limits, "is_self_host", lambda: False)
    space = make_space("audit-unarchive-quota")
    manager = make_member("audit-unarchive-quota-sm", space)
    stored = unit_product(space, count=2, name="Stored drill", with_qr=False)
    assert patch_product(manager, stored, {"is_archived": True}).status_code == 200
    unit_product(space, count=1, name="Shop drill", with_qr=False)
    space.resource_limit_overrides = {"assets": 2}
    space.save(update_fields=["resource_limit_overrides"])

    refused = patch_product(manager, stored, {"is_archived": False})

    # One live unit plus the archived item's two would be three against a cap of two.
    assert refused.status_code == 400, refused.data
    assert InventoryProduct.objects.get(pk=stored.pk).is_archived is True

    empty = quantity_product(space, name="Empty shelf item", total=0)
    assert patch_product(manager, empty, {"is_archived": True}).status_code == 200
    space.resource_limit_overrides = {"assets": 0}
    space.save(update_fields=["resource_limit_overrides"])
    # An item with no units adds nothing, so it is never blocked by the asset cap.
    assert patch_product(manager, empty, {"is_archived": False}).status_code == 200


def test_analytics_summary_drops_retired_units_and_archived_items():
    space = make_space("audit-summary")
    manager = make_member("audit-summary-sm", space)
    product = unit_product(space, count=2, name="Summary drill")
    client = authenticated_client(manager)
    url = reverse("analytics-summary", args=[space.id])

    def summary():
        response = client.get(url)
        assert response.status_code == 200, response.data
        return response.data

    before = summary()
    assert (before["assets"], before["available_quantity"]) == (2, 2)

    assert retire_unit(manager, units(product)[0]).status_code == 200
    assert_invariant(product)
    after_retire = summary()
    assert (after_retire["assets"], after_retire["available_quantity"]) == (1, 1)

    assert patch_product(manager, product, {"is_archived": True}).status_code == 200
    archived = summary()
    assert (archived["products"], archived["assets"], archived["available_quantity"]) == (0, 0, 0)


def test_staff_low_stock_filter_matches_the_public_limited_rule():
    from apps.inventory.public_availability import _status_label
    from tests.return_helpers import make_product

    space = make_space("audit-low-rule")
    manager = make_member("audit-low-rule-sm", space)
    products = [
        make_product(space, name=f"Rule {total}-{available}", total_quantity=total, available_quantity=available)
        for total in range(0, 13)
        for available in range(0, total + 1)
    ]
    response = authenticated_client(manager).get(
        f"{API}/makerspace/{space.pk}/inventory?page_size=1000&low_stock=true"
    )

    assert response.status_code == 200, response.data
    flagged = {row["id"] for row in response.data["results"]}
    assert flagged == {p.pk for p in products if _status_label(p) != "Available"}

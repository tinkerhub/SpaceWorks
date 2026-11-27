"""The dashboard's "Out of stock" tile follows every stock and archive change.

Regression for the report that marking units broken or archiving an item "didn't show"
on the counts: the tile read the live product rows but still counted archived items, so
archiving an empty item left the tile unchanged while the Inventory tab it links to
(which hides archived rows by default) no longer listed it.
"""

import pytest

from tests.return_helpers import authenticated_client, make_member, make_product, make_space

pytestmark = pytest.mark.django_db


def _out_of_stock(client, makerspace):
    response = client.get(f"/api/v1/admin/makerspace/{makerspace.id}/dashboard")
    assert response.status_code == 200
    return response.data["low_stock"]


def test_out_of_stock_tile_ignores_archived_items_and_follows_archive_toggles():
    makerspace = make_space("dashboard-archive-freshness")
    client = authenticated_client(make_member("dashboard-archive-manager", makerspace))
    empty = make_product(makerspace, name="Empty soldering iron", total_quantity=0, available_quantity=0)
    make_product(makerspace, name="Archived empty drill", total_quantity=0, available_quantity=0, is_archived=True)
    make_product(makerspace, name="Stocked multimeter")

    assert _out_of_stock(client, makerspace) == 1

    archived = client.patch(f"/api/v1/admin/inventory/{empty.id}", {"is_archived": True}, format="json")
    assert archived.status_code == 200
    assert _out_of_stock(client, makerspace) == 0

    restored = client.patch(f"/api/v1/admin/inventory/{empty.id}", {"is_archived": False}, format="json")
    assert restored.status_code == 200
    assert _out_of_stock(client, makerspace) == 1


def test_out_of_stock_tile_counts_an_item_once_its_last_unit_is_marked_broken():
    makerspace = make_space("dashboard-broken-freshness")
    client = authenticated_client(make_member("dashboard-broken-manager", makerspace))
    product = make_product(makerspace, name="Last oscilloscope", total_quantity=1, available_quantity=1)

    assert _out_of_stock(client, makerspace) == 0

    moved = client.post(
        f"/api/v1/admin/inventory/{product.id}/adjust-quantity",
        {"delta_available": -1, "delta_damaged": 1, "delta_lost": 0, "reason": "Screen cracked."},
        format="json",
    )
    assert moved.status_code == 200
    assert _out_of_stock(client, makerspace) == 1

    listed = client.get(f"/api/v1/admin/makerspace/{makerspace.id}/inventory?archived=false")
    row = next(item for item in listed.data["results"] if item["id"] == product.id)
    assert (row["available_quantity"], row["damaged_quantity"]) == (0, 1)

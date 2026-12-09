import pytest
from rest_framework.test import APIClient

from apps.inventory.models import PublicAvailabilityMode
from apps.inventory.public_stats import build_public_stats
from tests.test_public_inventory import create_product, public_inventory_url
from tests.test_public_stats import make_request_item
from tests.return_helpers import make_space

pytestmark = pytest.mark.django_db


def test_public_usage_ranking_and_lending_totals_require_exact_count_opt_in():
    space = make_space("public-count-privacy")
    space.public_inventory_enabled = True
    space.save(update_fields=["public_inventory_enabled"])
    for name, mode, show_count, issued in (
        ("Z Visible", PublicAvailabilityMode.EXACT_COUNT, True, 1),
        ("A Hidden", PublicAvailabilityMode.HIDDEN, True, 5),
        ("B Status only", PublicAvailabilityMode.STATUS_ONLY, True, 10),
        ("C Count disabled", PublicAvailabilityMode.EXACT_COUNT, False, 15),
    ):
        product = create_product(
            space, name=name, total_quantity=issued, issued_quantity=issued,
            public_availability_mode=mode, show_public_count=show_count,
        )
        make_request_item(space, product, name.replace(" ", "-"), quantity=issued)

    response = APIClient().get(public_inventory_url(space), {"sort": "most_used"})

    assert response.status_code == 200
    assert [row["name"] for row in response.data["results"]] == [
        "Z Visible", "A Hidden", "B Status only", "C Count disabled",
    ]
    assert build_public_stats(space)["hardware"]["most_popular"] == [
        {"name": "Z Visible", "times_lent": 1, "total_quantity_lent": 1},
    ]

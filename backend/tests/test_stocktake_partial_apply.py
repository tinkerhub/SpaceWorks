"""A line whose item changed since the count is skipped; the rest of the stocktake applies."""
import pytest
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.inventory.models import InventoryAsset, TrackingMode
from apps.operations import services
from apps.operations.models import StocktakeLedgerEntry, StocktakeLine, StocktakeSession
from tests.return_helpers import authenticated_client, make_product, make_space, make_user

pytestmark = pytest.mark.django_db


def _setup(slug):
    makerspace = make_space(slug)
    actor = make_user(f"{slug}-super", role=User.Role.SUPERADMIN, access_status=User.AccessStatus.ACTIVE)
    stocktake = StocktakeSession.objects.create(
        makerspace=makerspace, started_by=actor, status=StocktakeSession.Status.APPROVED,
    )
    return makerspace, actor, stocktake


def _line(stocktake, **fields):
    return StocktakeLine.objects.create(stocktake=stocktake, condition=StocktakeLine.Condition.AVAILABLE, **fields)


def test_issued_asset_line_is_skipped_and_the_product_line_still_applies():
    makerspace, actor, stocktake = _setup("stocktake-partial-api")
    counted = make_product(makerspace, name="Counted Meter", total_quantity=5, available_quantity=5)
    unit_product = make_product(
        makerspace, name="Scope", tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=1, available_quantity=1,
    )
    asset = InventoryAsset.objects.create(makerspace=makerspace, product=unit_product, asset_tag="SCOPE-1")
    _line(stocktake, product=counted, expected_quantity=5, counted_quantity=4, variance_quantity=-1)
    stale = _line(stocktake, asset=asset, expected_quantity=1, counted_quantity=1)
    asset.status = InventoryAsset.Status.ISSUED
    asset.save(update_fields=["status", "updated_at"])

    response = authenticated_client(actor).post(f"/api/v1/admin/stocktakes/{stocktake.pk}/apply-adjustments")

    assert response.status_code == 200, response.data
    assert response.data["status"] == StocktakeSession.Status.APPLIED
    assert [line["line_id"] for line in response.data["skipped_lines"]] == [stale.pk]
    assert response.data["skipped_lines"][0]["label"] == "SCOPE-1"
    counted.refresh_from_db()
    asset.refresh_from_db()
    assert counted.available_quantity == 4
    assert asset.status == InventoryAsset.Status.ISSUED
    assert not StocktakeLedgerEntry.objects.filter(line=stale).exists()
    entry = AuditLog.objects.get(action="stocktake.adjustments_applied", target_id=str(stocktake.pk))
    assert entry.meta["applied_lines"] == 1
    assert entry.meta["skipped_lines"][0]["line_id"] == stale.pk


def test_unknown_condition_line_no_longer_blocks_apply():
    makerspace, actor, stocktake = _setup("stocktake-partial-unknown")
    product = make_product(makerspace, name="Mystery Box", total_quantity=3, available_quantity=3)
    StocktakeLine.objects.create(
        stocktake=stocktake, product=product, condition=StocktakeLine.Condition.UNKNOWN,
        expected_quantity=0, counted_quantity=1, variance_quantity=1,
    )

    applied = services.apply_stocktake_adjustments(actor, stocktake)

    assert applied.status == StocktakeSession.Status.APPLIED
    assert "Unknown" in applied.skipped_lines[0]["reason"]
    product.refresh_from_db()
    assert product.available_quantity == 3


def test_product_line_on_a_since_converted_item_is_skipped_not_refusing_the_apply():
    # Product lines on unit-tracked items are refused at count time, so at apply time such a
    # line means the item was converted after it was counted: skipped, like any stale line.
    makerspace, actor, stocktake = _setup("stocktake-partial-converted")
    good = make_product(makerspace, name="Good", total_quantity=5, available_quantity=5)
    individual = make_product(
        makerspace, name="Units", tracking_mode=TrackingMode.INDIVIDUAL, total_quantity=1, available_quantity=1,
    )
    _line(stocktake, product=good, expected_quantity=5, counted_quantity=4, variance_quantity=-1)
    converted = _line(stocktake, product=individual, expected_quantity=1, counted_quantity=2, variance_quantity=1)

    applied = services.apply_stocktake_adjustments(actor, stocktake)

    assert applied.status == StocktakeSession.Status.APPLIED
    assert [line["line_id"] for line in applied.skipped_lines] == [converted.pk]
    assert "unit tracking" in applied.skipped_lines[0]["reason"]
    good.refresh_from_db()
    individual.refresh_from_db()
    assert good.available_quantity == 4
    assert (individual.total_quantity, individual.available_quantity) == (1, 1)
    assert not StocktakeLedgerEntry.objects.filter(line=converted).exists()


def test_malformed_line_still_refuses_the_whole_apply():
    # A line naming another makerspace's product is malformed, not stale: the count
    # refuses it and nothing after the count can produce it.
    makerspace, actor, stocktake = _setup("stocktake-partial-malformed")
    good = make_product(makerspace, name="Good", total_quantity=5, available_quantity=5)
    foreign = make_product(make_space("stocktake-partial-foreign"), name="Foreign", total_quantity=2, available_quantity=2)
    _line(stocktake, product=good, expected_quantity=5, counted_quantity=4, variance_quantity=-1)
    _line(stocktake, product=foreign, expected_quantity=2, counted_quantity=1, variance_quantity=-1)

    with pytest.raises(ValidationError):
        services.apply_stocktake_adjustments(actor, stocktake)

    good.refresh_from_db()
    stocktake.refresh_from_db()
    assert good.available_quantity == 5
    assert stocktake.status == StocktakeSession.Status.APPROVED
    assert not StocktakeLedgerEntry.objects.exists()
    foreign.refresh_from_db()
    assert foreign.available_quantity == 2

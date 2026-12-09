"""A problem-reported self-checkout return quarantines the units until staff triage."""
import pytest
from django.db import transaction
from django.test import override_settings

from apps.hardware_requests.models import PublicProblemReport
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from tests.return_helpers import authenticated_client, make_member
from tests.test_public_self_checkout import (
    checkout_payload,
    checkout_url,
    eligible_member,
    make_asset_qr,
    make_product,
    make_qr,
    make_space,
    member_client,
    return_payload,
    return_url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_api_client_auth")]


@pytest.fixture
def no_api_client_auth():
    with override_settings(API_CLIENT_AUTH_REQUIRED=False):
        yield


def _checkout_and_report(makerspace, user, qr):
    client = member_client(user)
    assert client.post(checkout_url(makerspace), checkout_payload(makerspace, user, qr.payload), format="json").status_code == 201
    returned = client.post(
        return_url(makerspace),
        return_payload(makerspace, user, qr.payload, report_problem=True, problem_note="Wobbly."),
        format="json",
    )
    assert returned.status_code == 200, returned.data
    return PublicProblemReport.objects.get()


def _triage(makerspace, report, outcome, quantity=1):
    manager = make_member(f"{makerspace.slug}-manager", makerspace)
    item = report.request.items.get()
    body = {"outcome": outcome, "note": "Checked.", "resolutions": []}
    if outcome != "no_issue":
        body["resolutions"] = [{"item_id": item.id, "quantity": quantity}]
    return authenticated_client(manager).post(
        f"/api/v1/admin/makerspace/{makerspace.id}/problem-reports/{report.id}/triage",
        body,
        format="json",
    )


def _quantity_setup(slug):
    makerspace = make_space(slug)
    user = eligible_member(makerspace)
    product = make_product(makerspace, public_self_checkout_enabled=True, total_quantity=1, available_quantity=1)
    return makerspace, user, product, make_qr(makerspace, product)


def test_reported_quantity_return_is_quarantined_and_not_checkout_able():
    makerspace, user, product, qr = _quantity_setup("quarantine-qty")
    report = _checkout_and_report(makerspace, user, qr)

    product.refresh_from_db()
    assert (product.available_quantity, product.issued_quantity, product.needs_fix_quantity) == (0, 0, 1)
    assert report.request.items.get().needs_fix_quantity == 1
    other = eligible_member(makerspace, username="member-2")
    again = member_client(other).post(checkout_url(makerspace), checkout_payload(makerspace, other, qr.payload), format="json")
    assert again.status_code == 400


def test_reported_individual_return_puts_asset_in_maintenance():
    makerspace = make_space("quarantine-unit")
    user = eligible_member(makerspace)
    product = make_product(
        makerspace, public_self_checkout_enabled=True, tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=1, available_quantity=1,
    )
    asset = InventoryAsset.objects.create(
        makerspace=makerspace, product=product, asset_tag="Q-UNIT-1", public_self_checkout_enabled=True,
    )
    _checkout_and_report(makerspace, user, make_asset_qr(makerspace, asset))

    asset.refresh_from_db()
    product.refresh_from_db()
    assert asset.status == InventoryAsset.Status.MAINTENANCE
    assert (product.available_quantity, product.issued_quantity, product.needs_fix_quantity) == (0, 0, 1)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("no_issue", (1, 0, 0, 0)),
        ("damaged", (0, 1, 0, 0)),
        ("missing", (0, 0, 1, 0)),
        ("needs_fix", (0, 0, 0, 1)),
    ],
)
def test_triage_settles_the_quarantine(outcome, expected):
    makerspace, user, product, qr = _quantity_setup(f"quarantine-triage-{outcome}")
    report = _checkout_and_report(makerspace, user, qr)

    response = _triage(makerspace, report, outcome)

    assert response.status_code == 200, response.data
    product.refresh_from_db()
    buckets = (product.available_quantity, product.damaged_quantity, product.lost_quantity, product.needs_fix_quantity)
    assert buckets == expected
    assert product.total_quantity == 1


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        ("no_issue", InventoryAsset.Status.AVAILABLE),
        ("damaged", InventoryAsset.Status.DAMAGED),
        ("missing", InventoryAsset.Status.LOST),
        ("needs_fix", InventoryAsset.Status.MAINTENANCE),
    ],
)
def test_triage_settles_a_quarantined_unit(outcome, status):
    makerspace = make_space(f"quarantine-unit-{outcome}")
    user = eligible_member(makerspace)
    product = make_product(
        makerspace, public_self_checkout_enabled=True, tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=1, available_quantity=1,
    )
    asset = InventoryAsset.objects.create(
        makerspace=makerspace, product=product, asset_tag=f"Q-{outcome}", public_self_checkout_enabled=True,
    )
    report = _checkout_and_report(makerspace, user, make_asset_qr(makerspace, asset))

    response = _triage(makerspace, report, outcome)

    assert response.status_code == 200, response.data
    asset.refresh_from_db()
    assert asset.status == status
    product.refresh_from_db()
    assert product.needs_fix_quantity == (1 if outcome == "needs_fix" else 0)
    assert product.available_quantity == (1 if outcome == "no_issue" else 0)


def test_triage_after_staff_scrapped_the_quarantined_unit_leaves_healthy_stock_alone():
    makerspace = make_space("quarantine-scrapped")
    user = eligible_member(makerspace)
    product = make_product(makerspace, public_self_checkout_enabled=True, total_quantity=2, available_quantity=2)
    report = _checkout_and_report(makerspace, user, make_qr(makerspace, product))
    with (
        pytest.raises(availability.InsufficientStock, match="Triage the open problem reports"),
        transaction.atomic(),
    ):
        availability.scrap_from_needs_fix(product, 1)

    # Reproduce the stored state from deployments that allowed scrapping before triage.
    assert InventoryProduct.objects.filter(
        pk=product.pk, total_quantity=2, available_quantity=1, needs_fix_quantity=1,
    ).update(total_quantity=1, needs_fix_quantity=0) == 1

    response = _triage(makerspace, report, "damaged")

    assert response.status_code == 200, response.data
    product.refresh_from_db()
    # The broken unit already left with the scrap; the healthy one stays available.
    assert (product.total_quantity, product.available_quantity, product.damaged_quantity) == (1, 1, 0)
    item = report.request.items.get()
    assert (item.damaged_quantity, item.needs_fix_quantity) == (1, 0)


def test_triage_after_staff_retired_the_quarantined_unit_still_records_the_outcome():
    makerspace = make_space("quarantine-retired")
    user = eligible_member(makerspace)
    product = make_product(
        makerspace, public_self_checkout_enabled=True, tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=1, available_quantity=1,
    )
    asset = InventoryAsset.objects.create(
        makerspace=makerspace, product=product, asset_tag="Q-RETIRED", public_self_checkout_enabled=True,
    )
    report = _checkout_and_report(makerspace, user, make_asset_qr(makerspace, asset))
    with transaction.atomic():
        availability.retire_asset(InventoryAsset.objects.select_for_update().get(pk=asset.pk), make_member("retirer", makerspace))

    response = _triage(makerspace, report, "damaged")

    assert response.status_code == 200, response.data
    asset.refresh_from_db()
    assert asset.status == InventoryAsset.Status.RETIRED
    assert report.request.items.get().damaged_quantity == 1


def test_triage_after_staff_repaired_the_quarantined_unit_leaves_it_in_service():
    # The unit-tracked twin of the scrapped-quantity case: a repaired unit is healthy
    # stock again, so triage records the outcome without taking it back out of service.
    makerspace = make_space("quarantine-repaired")
    user = eligible_member(makerspace)
    product = make_product(
        makerspace, public_self_checkout_enabled=True, tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=1, available_quantity=1,
    )
    asset = InventoryAsset.objects.create(
        makerspace=makerspace, product=product, asset_tag="Q-REPAIRED", public_self_checkout_enabled=True,
    )
    report = _checkout_and_report(makerspace, user, make_asset_qr(makerspace, asset))
    with transaction.atomic():
        availability.move_asset_status(
            InventoryAsset.objects.select_for_update().get(pk=asset.pk), InventoryAsset.Status.AVAILABLE
        )

    response = _triage(makerspace, report, "damaged")

    assert response.status_code == 200, response.data
    asset.refresh_from_db()
    product.refresh_from_db()
    assert asset.status == InventoryAsset.Status.AVAILABLE
    assert (product.available_quantity, product.damaged_quantity, product.needs_fix_quantity) == (1, 0, 0)
    assert report.request.items.get().damaged_quantity == 1

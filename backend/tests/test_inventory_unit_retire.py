"""Retiring one unit, and collision-free unit tag numbering."""
import pytest
from django.db import transaction

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.boxes.models import QrCode
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from tests.handout_roles import make_handout_member
from tests.return_helpers import authenticated_client, make_member, make_product, make_space, make_user

pytestmark = pytest.mark.django_db


def generate(user, product, count):
    response = authenticated_client(user).post(
        f"/api/v1/admin/products/{product.pk}/assets/generate", {"count": count}, format="json"
    )
    assert response.status_code == 201, response.data
    product.refresh_from_db()
    return response


def unit_product(manager, space, count=3):
    product = make_product(space, total_quantity=0, available_quantity=0)
    generate(manager, product, count)
    return product, list(InventoryAsset.objects.filter(product=product).order_by("pk"))


def retire(user, asset):
    return authenticated_client(user).post(f"/api/v1/admin/assets/{asset.pk}/retire")


def active_qr(asset):
    return QrCode.objects.filter(
        target_type=QrCode.TargetType.ASSET, target_id=asset.pk, status=QrCode.Status.ACTIVE
    ).first()


def test_retire_drops_the_unit_from_stock_and_revokes_its_qr():
    space = make_space("retire-ok")
    manager = make_member("retire-ok-sm", space)
    product, assets = unit_product(manager, space)
    qr = active_qr(assets[0])

    response = retire(manager, assets[0])

    assert response.status_code == 200, response.data
    assert response.data["status"] == InventoryAsset.Status.RETIRED
    product.refresh_from_db()
    assert (product.total_quantity, product.available_quantity) == (2, 2)
    qr.refresh_from_db()
    assert qr.status == QrCode.Status.REVOKED and qr.revoked_at is not None
    log = AuditLog.objects.get(action="asset.retired", target_id=str(assets[0].pk))
    assert log.meta["previous_status"] == "available" and log.meta["revoked_qr_ids"] == [qr.pk]


def test_retire_refuses_an_issued_unit_and_changes_nothing():
    space = make_space("retire-issued")
    manager = make_member("retire-issued-sm", space)
    product, assets = unit_product(manager, space)
    with transaction.atomic():
        availability.move_asset_status(
            InventoryAsset.objects.select_for_update().get(pk=assets[0].pk), InventoryAsset.Status.ISSUED
        )

    response = retire(manager, assets[0])

    assert response.status_code == 409
    assert "returned" in response.data["detail"]
    assets[0].refresh_from_db()
    assert assets[0].status == InventoryAsset.Status.ISSUED
    assert active_qr(assets[0]) is not None


def test_retire_refuses_a_unit_on_an_open_loan():
    space = make_space("retire-loan")
    manager = make_member("retire-loan-sm", space)
    _product, assets = unit_product(manager, space)
    requester = make_user("retire-loan-borrower")
    request = HardwareRequest.objects.create(
        makerspace=space, requester=requester, requester_username=requester.username,
        status=HardwareRequest.Status.ISSUED,
    )
    PublicToolLoan.objects.create(
        makerspace=space, request=request, requester=requester, qr_code=active_qr(assets[0]),
        target_type="asset", target_id=assets[0].pk, target_label="Scope unit",
    )

    response = retire(manager, assets[0])

    assert response.status_code == 409
    assert "open loan" in response.data["detail"]
    assets[0].refresh_from_db()
    assert assets[0].status == InventoryAsset.Status.AVAILABLE


def test_retire_refuses_the_last_unit_held_for_an_accepted_request():
    space = make_space("retire-held")
    manager = make_member("retire-held-sm", space)
    product, assets = unit_product(manager, space, count=1)
    # Accepting reserves on the product only; the asset row stays AVAILABLE until handover.
    InventoryProduct.objects.filter(pk=product.pk).update(available_quantity=0, reserved_quantity=1)

    response = retire(manager, assets[0])

    assert response.status_code == 409
    assert "accepted request" in response.data["detail"]
    product.refresh_from_db()
    assert (product.total_quantity, product.reserved_quantity) == (1, 1)


def test_retire_needs_edit_inventory():
    space = make_space("retire-perm")
    manager = make_member("retire-perm-sm", space)
    viewer = make_handout_member("retire-perm-view", space, slug="viewer", actions=(rbac.Action.VIEW_INVENTORY,))
    _product, assets = unit_product(manager, space)

    assert retire(viewer, assets[0]).status_code == 403
    assets[0].refresh_from_db()
    assert assets[0].status == InventoryAsset.Status.AVAILABLE


def test_retire_refuses_quantity_items_and_already_retired_units():
    space = make_space("retire-twice")
    manager = make_member("retire-twice-sm", space)
    product, assets = unit_product(manager, space)
    assert retire(manager, assets[0]).status_code == 200
    assert retire(manager, assets[0]).status_code == 409
    assert authenticated_client(manager).post(f"/api/v1/admin/inventory/{product.pk}/convert-to-quantity").status_code == 200
    assert retire(manager, assets[1]).status_code == 409


def test_generate_never_relabels_a_retired_unit():
    space = make_space("retire-regen")
    manager = make_member("retire-regen-sm", space)
    product, assets = unit_product(manager, space, count=2)
    assert retire(manager, assets[0]).status_code == 200

    generate(manager, product, 1)

    assert active_qr(assets[0]) is None
    assert InventoryAsset.objects.filter(product=product).count() == 3
    product.refresh_from_db()
    assert product.total_quantity == 2


def test_generate_numbers_past_a_unit_that_moved_to_another_product():
    space = make_space("tag-moved")
    manager = make_member("tag-moved-sm", space)
    product, assets = unit_product(manager, space, count=2)
    other = make_product(space, name="Other", tracking_mode=TrackingMode.INDIVIDUAL,
                         total_quantity=0, available_quantity=0)
    # The unit tagged -0002 now belongs elsewhere; counting the product's own rows
    # would number the next unit -0002 again and hit uniq_asset_tag_per_makerspace.
    InventoryAsset.objects.filter(pk=assets[1].pk).update(product=other)

    generate(manager, product, 1)

    tags = sorted(InventoryAsset.objects.filter(product=product).values_list("asset_tag", flat=True))
    assert tags == [f"{product.pk}-0001", f"{product.pk}-0003"]


def test_retired_units_free_their_asset_quota_and_never_get_a_new_qr():
    from apps.makerspaces.limits_usage import _COUNTERS

    space = make_space("retire-quota")
    manager = make_member("retire-quota-sm", space)
    product, assets = unit_product(manager, space)
    assert retire(manager, assets[0]).status_code == 200

    assert _COUNTERS["assets"](space) == 2
    response = authenticated_client(manager).post(f"/api/v1/admin/assets/{assets[0].pk}/qr")
    assert response.status_code == 400
    assert "retired" in str(response.data)
    assert active_qr(assets[0]) is None

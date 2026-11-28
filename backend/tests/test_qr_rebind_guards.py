"""Same-makerspace QR rebind refuses subjects that are mid-workflow, gone or the wrong kind."""
import pytest

from apps.boxes.models import QrCode
from apps.inventory.models import InventoryAsset, TrackingMode
from tests.return_helpers import authenticated_client, make_member, make_product, make_space

pytestmark = pytest.mark.django_db


def _qr(makerspace, target_type, target_id):
    return QrCode.objects.create(makerspace=makerspace, target_type=target_type, target_id=target_id)


def _rebind(actor, qr, target_type, target_id):
    return authenticated_client(actor).post(
        f"/api/v1/admin/qr/{qr.id}/rebind-target",
        {"target_type": target_type, "target_id": target_id, "new_name": ""},
        format="json",
    )


def _unit_setup(slug):
    makerspace = make_space(slug)
    actor = make_member(f"{slug}-manager", makerspace)
    product = make_product(
        makerspace, name=f"{slug} tool", tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=2, available_quantity=2,
    )
    old = InventoryAsset.objects.create(makerspace=makerspace, product=product, asset_tag=f"{slug}-1")
    new = InventoryAsset.objects.create(makerspace=makerspace, product=product, asset_tag=f"{slug}-2")
    qr = _qr(makerspace, QrCode.TargetType.ASSET, old.id)
    return makerspace, actor, old, new, qr


@pytest.mark.parametrize("status", [
    InventoryAsset.Status.RESERVED,
    InventoryAsset.Status.ISSUED,
    InventoryAsset.Status.RETIRED,
    InventoryAsset.Status.LOST,
])
@pytest.mark.parametrize("which", ["current", "new"])
def test_rebind_refuses_unit_in_a_blocked_status(status, which):
    _, actor, old, new, qr = _unit_setup(f"qr-guard-{status}-{which}")
    asset = old if which == "current" else new
    InventoryAsset.objects.filter(pk=asset.pk).update(status=status)

    response = _rebind(actor, qr, QrCode.TargetType.ASSET, new.id)

    assert response.status_code == 409, response.data
    assert f"The {which} unit" in str(response.data["detail"])
    qr.refresh_from_db()
    assert qr.target_id == old.id


def test_rebind_between_available_units_still_works():
    _, actor, old, new, qr = _unit_setup("qr-guard-ok")

    response = _rebind(actor, qr, QrCode.TargetType.ASSET, new.id)

    assert response.status_code == 200, response.data
    qr.refresh_from_db()
    assert qr.target_id == new.id


def test_rebind_refuses_product_qr_onto_individual_tracked_product():
    makerspace = make_space("qr-guard-individual")
    actor = make_member("qr-guard-individual-manager", makerspace)
    source = make_product(makerspace, name="Bulk resistors")
    target = make_product(
        makerspace, name="Scope", tracking_mode=TrackingMode.INDIVIDUAL,
        total_quantity=0, available_quantity=0,
    )
    qr = _qr(makerspace, QrCode.TargetType.PRODUCT, source.id)

    response = _rebind(actor, qr, QrCode.TargetType.PRODUCT, target.id)

    assert response.status_code == 400
    assert "unit QR codes" in str(response.data)


def test_rebind_refuses_archived_product():
    makerspace = make_space("qr-guard-archived")
    actor = make_member("qr-guard-archived-manager", makerspace)
    source = make_product(makerspace, name="Live")
    target = make_product(makerspace, name="Gone", is_archived=True)
    qr = _qr(makerspace, QrCode.TargetType.PRODUCT, source.id)

    response = _rebind(actor, qr, QrCode.TargetType.PRODUCT, target.id)

    assert response.status_code == 400
    assert "archived" in str(response.data)
    qr.refresh_from_db()
    assert qr.target_id == source.id

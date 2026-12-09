import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from tests.return_helpers import authenticated_client, make_member, make_space
from tests.test_warranty import make_asset, warranty_payload

pytestmark = pytest.mark.django_db


def test_warranty_put_audits_dates_and_redacts_contact_and_skips_identical_put():
    space = make_space("warranty-date-audit")
    actor = make_member("warranty-date-manager", space)
    asset = make_asset(space)
    client = authenticated_client(actor)
    url = reverse("admin-asset-warranty", args=[asset.pk])

    first = warranty_payload()
    assert client.put(url, first, format="json").status_code == 200
    assert client.put(url, first, format="json").status_code == 200
    changed = {**first, "warranty_expires_on": "2099-01-01", "vendor_contact": "private@example.com"}
    assert client.put(url, changed, format="json").status_code == 200

    created = AuditLog.objects.get(action="warranty.created")
    assert created.meta["asset_id"] == asset.pk
    assert created.meta["after"]["purchased_on"] == first["purchased_on"]
    updated = AuditLog.objects.get(action="warranty.updated")
    assert updated.meta["before"]["warranty_expires_on"] == first["warranty_expires_on"]
    assert updated.meta["after"]["warranty_expires_on"] == "2099-01-01"
    assert updated.meta["vendor_contact_changed"] is True
    assert "private@example.com" not in str(updated.meta)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("kind", ["warranty", "procurement"])
def test_native_document_delete_attributes_a_canonical_event(kind, monkeypatch):
    from apps.procurement import storage as receipt_storage
    from apps.procurement.models import ToBuyItem, ToBuyReceipt
    from apps.warranty import storage as warranty_storage
    from apps.warranty.models import Warranty, WarrantyDocument
    from tests.qr_target_safety_helpers import native_client, superadmin

    space = make_space(f"native-doc-{kind}")
    actor = superadmin()
    if kind == "warranty":
        warranty = Warranty.objects.create(makerspace=space, asset=make_asset(space))
        key = warranty_storage.warranty_object_key(space.pk, warranty.pk, "pdf")
        document = WarrantyDocument.objects.create(
            warranty=warranty, object_key=key, original_filename="proof.pdf",
            content_type="application/pdf", size_bytes=5, uploaded_by=actor,
        )
        monkeypatch.setattr(warranty_storage, "delete_object", lambda *_args, **_kwargs: None)
        url_name, action = "warranty_warrantydocument", "warranty.document_removed"
    else:
        purchase = ToBuyItem.objects.create(makerspace=space, kind=ToBuyItem.Kind.HARDWARE, name="Drill")
        key = receipt_storage.receipt_object_key(space.pk, purchase.pk, "pdf")
        document = ToBuyReceipt.objects.create(to_buy_item=purchase, object_key=key, uploaded_by=actor)
        monkeypatch.setattr(receipt_storage, "delete_object", lambda *_args, **_kwargs: None)
        url_name, action = "procurement_tobuyreceipt", "procurement.receipt_removed"

    response = native_client(actor).post(reverse(f"admin:{url_name}_delete", args=[document.pk]), {"post": "yes"})

    assert response.status_code == 302
    event = AuditLog.objects.get(action=action, target_type=document._meta.label_lower, target_id=str(document.pk))
    assert event.actor_id == actor.pk
    assert event.makerspace_id == space.pk

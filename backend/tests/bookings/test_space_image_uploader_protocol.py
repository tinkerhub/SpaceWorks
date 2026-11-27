"""`spaces/<pk>/image/` speaks the console ImageUploader protocol (POST presign, PUT attach)."""

import pytest
from django.urls import reverse

from apps.bookings import storage
from apps.bookings.models import BookableSpace
from tests.bookings.test_space_images import setup_space

pytestmark = pytest.mark.django_db(transaction=True)


def test_post_presigns_flat_and_put_attaches(monkeypatch, django_capture_on_commit_callbacks):
    makerspace, target, client = setup_space("space-image-protocol")
    url = reverse("admin-bookable-space-image-delete", kwargs={"pk": target.pk})
    monkeypatch.setattr(
        storage, "presigned_upload",
        lambda key, content_type: {"url": "https://bucket.test/upload", "method": "PUT", "headers": {"Content-Type": content_type}},
    )
    monkeypatch.setattr(storage, "finalize_upload", lambda key: storage.FinalizeResult("ok", 25))
    monkeypatch.setattr(storage, "sniff_is_valid_image", lambda key: True)

    presign = client.post(url, {"content_type": "image/png", "filename": "room.png"}, format="json")

    assert presign.status_code == 201
    assert presign.data["url"] == "https://bucket.test/upload" and presign.data["method"] == "PUT"
    key = presign.data["object_key"]
    assert key.startswith(f"spaces/{makerspace.pk}/{target.pk}/")
    with django_capture_on_commit_callbacks(execute=True):
        attached = client.put(url, {"object_key": key}, format="json")
    assert attached.status_code == 200
    target.refresh_from_db()
    assert target.image_key == key


def test_protocol_routes_refuse_inactive_spaces_and_bookings_off(monkeypatch):
    makerspace, target, client = setup_space("space-image-protocol-off")
    url = reverse("admin-bookable-space-image-delete", kwargs={"pk": target.pk})
    BookableSpace.objects.filter(pk=target.pk).update(is_active=False)
    assert client.post(url, {"content_type": "image/png", "filename": "a.png"}, format="json").status_code == 400
    BookableSpace.objects.filter(pk=target.pk).update(is_active=True)
    makerspace.enabled_modules = [key for key in makerspace.enabled_modules if key != "bookings"]
    makerspace.save(update_fields=["enabled_modules"])
    assert client.post(url, {"content_type": "image/png", "filename": "a.png"}, format="json").status_code == 400
    assert client.put(url, {"object_key": "x"}, format="json").status_code == 400

import threading
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.db import connection, connections

from apps.audit.models import AuditLog
from apps.evidence import storage as evidence_storage
from apps.evidence.finalization import charge_storage_once
from apps.evidence.models import EvidencePhoto, EvidenceUploadFinalization
from apps.inventory import public_image_storage
from apps.makerspaces.models import Makerspace
from tests.atomic_publication.store import png
from tests.inventory_lending_evidence_helpers import uploaded_images


def _photo(slug="post-finalize"):
    makerspace = Makerspace.objects.create(name=slug, slug=slug)
    uploader = get_user_model().objects.create_user(username=f"{slug}-uploader")
    return EvidencePhoto.objects.create(
        makerspace=makerspace,
        evidence_type=EvidencePhoto.EvidenceType.ISSUE,
        object_key=f"evidence/{makerspace.id}/issue/object",
        uploaded_by=uploader,
    )


@pytest.mark.django_db
def test_post_presign_targets_staging_and_replay_cannot_replace_final(
    monkeypatch, settings
):
    store = uploaded_images(monkeypatch, settings)
    photo = _photo()

    class FakePublicClient:
        def generate_presigned_post(self, *, Bucket, Key, Fields, Conditions, ExpiresIn):
            assert Bucket == settings.AWS_STORAGE_BUCKET_NAME
            assert Key == evidence_storage.staging_key(photo.object_key)
            assert Fields == {"Content-Type": "image/png"}
            assert {"Content-Type": "image/png"} in Conditions
            assert ["content-length-range", 1, settings.EVIDENCE_MAX_BYTES] in Conditions
            assert ExpiresIn == settings.EVIDENCE_URL_TTL_SECONDS
            return {"url": "http://minio/upload", "fields": {"key": Key, **Fields}}

    monkeypatch.setattr(evidence_storage, "_public_client", lambda: FakePublicClient())
    upload = evidence_storage.presigned_upload(photo.object_key, "image/png")
    assert upload["fields"]["key"] != photo.object_key

    staged_key = upload["fields"]["key"]
    original = png("blue")
    store.seed(staged_key, original, "image/png")
    first = evidence_storage.finalize_upload(photo, max_bytes=500)

    assert first.size == len(original)
    assert set(store.objects) == {photo.object_key}
    assert store.objects[photo.object_key][:2] == (original, "image/png")

    # The still-valid POST can only recreate staging. Idempotent finalization cleans
    # that replay and never copies it over the accepted final object.
    store.seed(staged_key, png("red"), "image/png")
    second = evidence_storage.finalize_upload(photo, max_bytes=500)

    assert second == first
    assert set(store.objects) == {photo.object_key}
    assert store.objects[photo.object_key][:2] == (original, "image/png")
    copies = [(args["CopySource"]["Key"], args["Key"]) for op, args in store.calls if op == "copy"]
    assert copies == [(staged_key, photo.object_key)]
    state = EvidenceUploadFinalization.objects.get(evidence=photo)
    assert state.status == EvidenceUploadFinalization.Status.FINALIZED


@pytest.mark.django_db(transaction=True)
def test_concurrent_post_finalization_promotes_exactly_once(monkeypatch, settings):
    store = uploaded_images(monkeypatch, settings)
    photo = _photo("post-concurrent")
    staged_key = evidence_storage.staging_key(photo.object_key)
    original = png()
    store.seed(staged_key, original, "image/png")
    copy_started = threading.Event()
    contender_claiming = threading.Event()
    release_copy = threading.Event()
    copy = store.copy_object

    def pause_copy(**kwargs):
        assert connection.in_atomic_block
        copy_started.set()
        assert release_copy.wait(timeout=10)
        return copy(**kwargs)

    monkeypatch.setattr(store, "copy_object", pause_copy)
    results = []
    errors = []

    def run(*, contender=False):
        def before_claim(execute, sql, params, many, context):
            if contender and 'FROM "evidence_evidencephoto"' in sql and "FOR UPDATE" in sql:
                contender_claiming.set()
            return execute(sql, params, many, context)

        try:
            current = EvidencePhoto.objects.get(pk=photo.pk)
            with connection.execute_wrapper(before_claim):
                results.append(evidence_storage.finalize_upload(current, max_bytes=500))
        except Exception as exc:  # pragma: no cover - asserted below
            errors.append(exc)
        finally:
            connections.close_all()

    owner = threading.Thread(target=run, daemon=True)
    contender = threading.Thread(target=run, kwargs={"contender": True}, daemon=True)
    owner.start()
    try:
        assert copy_started.wait(timeout=5), errors
        contender.start()
        assert contender_claiming.wait(timeout=5), errors
    finally:
        release_copy.set()
        owner.join(timeout=6)
        if contender.ident is not None:
            contender.join(timeout=6)

    assert not owner.is_alive() and not contender.is_alive()
    assert errors == []
    assert results == [evidence_storage.EvidenceValidationResult(len(original), "image/png")] * 2
    copies = [(args["CopySource"]["Key"], args["Key"]) for op, args in store.calls if op == "copy"]
    assert copies == [(staged_key, photo.object_key)]
    assert set(store.objects) == {photo.object_key}
    assert store.objects[photo.object_key][:2] == (original, "image/png")
    assert AuditLog.objects.filter(action="evidence.upload_finalized", target_id=str(photo.pk)).count() == 1


@pytest.mark.django_db
def test_put_evidence_quota_is_charged_once(monkeypatch, settings):
    settings.STORAGE_PRESIGN_METHOD = "put"
    photo = _photo("put-quota-once")
    EvidenceUploadFinalization.objects.create(
        evidence=photo,
        status=EvidenceUploadFinalization.Status.FINALIZED,
        size_bytes=321,
        content_type="image/png",
    )
    add_storage = Mock()
    monkeypatch.setattr("apps.makerspaces.limits.add_storage", add_storage)

    charge_storage_once(photo, 321)
    charge_storage_once(photo, 321)

    add_storage.assert_called_once_with(photo.makerspace, 321, no_key=False)


def test_public_image_post_finalize_retries_transient_missing_object(monkeypatch, settings):
    from tests.atomic_publication.store import Store, png

    settings.STORAGE_PRESIGN_METHOD = "post"
    settings.PUBLIC_IMAGE_MAX_BYTES = 500
    final_key = "printers/1/photo.png"
    staging_key = public_image_storage.staging_key(final_key)
    image = png()
    store = Store()
    sleeps = []

    def upload_after_initial_missing(delay):
        sleeps.append(delay)
        store.seed(staging_key, image, "image/png")

    monkeypatch.setattr(public_image_storage, "_client", lambda: store)
    monkeypatch.setattr(
        "apps.inventory.public_image_publication.time.sleep",
        upload_after_initial_missing,
    )

    result = public_image_storage.finalize_upload(final_key)

    assert result.status == "ok"
    assert result.size == len(image)
    assert sleeps == [0.2]
    assert [kwargs["Key"] for operation, kwargs in store.calls if operation == "get"] == [
        final_key, staging_key, final_key, staging_key, final_key,
    ]
    assert store.objects[final_key][:2] == (image, "image/png")
    assert staging_key not in store.objects and store.versions[staging_key] == {}

    # A still-valid upload may recreate staging, but cannot replace the final.
    final_object = store.objects[final_key]
    final_versions = store.versions[final_key].copy()
    store.seed(staging_key, png("red"), "image/png")
    assert public_image_storage.finalize_upload(final_key) == result
    assert store.objects[final_key] == final_object
    assert store.versions[final_key] == final_versions
    assert staging_key not in store.objects and store.versions[staging_key] == {}
    assert sleeps == [0.2]
    puts = [kwargs for operation, kwargs in store.calls if operation == "put"]
    assert len(puts) == 1
    assert puts[0]["IfNoneMatch"] == "*" and puts[0]["ContentType"] == "image/png"
    assert all(body.closed for body in store.streams + store.put_bodies)


def test_public_image_finalize_uses_observed_get_bytes_and_revalidates_winner(monkeypatch, settings):
    from tests.atomic_publication.store import Store, png

    settings.STORAGE_PRESIGN_METHOD = "put"
    settings.PUBLIC_IMAGE_MAX_BYTES = 500
    final_key = "items/1/object.png"
    staging_key = public_image_storage.staging_key(final_key)
    image, winner_image = png(), png("red")
    store = Store()  # GET deliberately reports ContentLength=1 for every object.
    staged_versions = [
        store.seed(staging_key, png("green"), "image/png"),
        store.seed(staging_key, image, "image/png"),
    ]
    neighbor_key = f"{staging_key}.neighbor"
    neighbor_version = store.seed(neighbor_key, image, "image/png")
    winner_versions = {}

    def publish_competing_winner(_kwargs):
        version = store.seed(final_key, winner_image, "image/png")
        winner_versions[version] = (winner_image, "image/png")

    def forbidden(*args, **kwargs):
        pytest.fail("Finalization must use GET snapshots and conditional PUT, without HEAD or COPY")

    store.before_put = publish_competing_winner
    monkeypatch.setattr(public_image_storage, "_client", lambda: store)
    _block_object_exists(monkeypatch, public_image_storage)
    monkeypatch.setattr(public_image_storage, "object_size", forbidden)
    monkeypatch.setattr(public_image_storage, "copy_object", forbidden)
    monkeypatch.setattr(store, "head_object", forbidden)

    result = public_image_storage.finalize_upload(final_key)

    assert result.status == "ok"
    assert result.size == len(winner_image) > 1
    assert store.objects[final_key][:2] == (winner_image, "image/png")
    assert store.versions[final_key] == winner_versions
    assert [kwargs["Key"] for operation, kwargs in store.calls if operation == "get"] == [
        final_key, staging_key, final_key,
    ]
    puts = [kwargs for operation, kwargs in store.calls if operation == "put"]
    assert len(puts) == 1
    assert puts[0]["IfNoneMatch"] == "*" and puts[0]["ContentType"] == "image/png"
    assert staging_key not in store.objects and store.versions[staging_key] == {}
    deleted = [item for operation, kwargs in store.calls if operation == "delete"
               for item in kwargs["Delete"]["Objects"]]
    assert deleted == [{"Key": staging_key, "VersionId": version} for version in staged_versions]
    assert store.versions[neighbor_key] == {neighbor_version: (image, "image/png")}
    assert all(body.closed for body in store.streams + store.put_bodies)

def test_evidence_presigned_upload_put_mode_signs_staging_key(monkeypatch, settings):
    settings.STORAGE_PRESIGN_METHOD = "put"

    class FakePublicClient:
        def generate_presigned_url(self, operation, Params, ExpiresIn):
            assert operation == "put_object"
            assert Params == {
                "Bucket": settings.AWS_STORAGE_BUCKET_NAME,
                "Key": "staging/evidence/1/issue/x",
                "ContentType": "image/jpeg",
            }
            assert ExpiresIn == settings.EVIDENCE_URL_TTL_SECONDS
            return "http://minio/evidence-put"

    monkeypatch.setattr(
        "apps.evidence.storage._public_client",
        lambda: FakePublicClient(),
    )

    upload = evidence_storage.presigned_upload("evidence/1/issue/x", "image/jpeg")

    assert upload == {
        "url": "http://minio/evidence-put",
        "method": "PUT",
        "headers": {"Content-Type": "image/jpeg"},
    }

def _block_object_exists(monkeypatch, module):
    if hasattr(module, "object_exists"):
        monkeypatch.setattr(
            module,
            "object_exists",
            lambda key: pytest.fail("unexpected object_exists call"),
        )

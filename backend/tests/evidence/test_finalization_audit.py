from unittest.mock import Mock
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from apps.audit.models import AuditLog
from apps.evidence import create_only, storage
from tests.atomic_publication.store import png
from tests.evidence.safety_access_helpers import EvidenceStore, original_validator
from tests.test_issue import make_issue_evidence, make_member, make_space


@pytest.mark.django_db
def test_finalization_and_replay_record_one_redacted_event(settings, monkeypatch):
    monkeypatch.setattr(storage, "delete_object", lambda key: None)
    space = make_space("finalization-audit")
    uploader = make_member("finalization-auditor", space)
    photo = make_issue_evidence(space, uploader)

    first = storage.finalize_upload(photo, settings.EVIDENCE_MAX_BYTES)
    second = storage.finalize_upload(photo, settings.EVIDENCE_MAX_BYTES)

    event = AuditLog.objects.get(action="evidence.upload_finalized", target_id=str(photo.pk))
    assert first == second
    assert event.makerspace_id == space.pk
    assert event.meta["before"] == {"status": "promoting"}
    assert event.meta["after"] == {
        "status": "finalized", "bytes": first.size, "content_type": first.content_type,
    }


@pytest.mark.django_db
def test_stale_owner_cannot_publish_its_journal_after_takeover():
    from uuid import uuid4

    from apps.evidence.finalization import FinalizationInProgress, _claim, _complete
    from apps.evidence.models import EvidenceUploadFinalization

    space = make_space("finalization-token")
    uploader = make_member("finalization-token-owner", space)
    photo = make_issue_evidence(space, uploader)
    old_token, _ = _claim(photo.pk)
    current_token = uuid4()
    EvidenceUploadFinalization.objects.filter(evidence=photo).update(claim_token=current_token)
    result = storage.EvidenceValidationResult(size=100, content_type="image/png")

    with pytest.raises(FinalizationInProgress):
        _complete(photo.pk, old_token, result)

    assert _complete(photo.pk, current_token, result) == result
    assert AuditLog.objects.filter(action="evidence.upload_finalized", target_id=str(photo.pk)).count() == 1


def test_conditional_publish_conflict_cannot_replace_final_bytes(monkeypatch, settings):
    monkeypatch.setattr(create_only, "_store_support", {})
    class ExistingObject:
        def put_object(self, **kwargs):
            assert kwargs["IfNoneMatch"] == "*"
            assert kwargs["Body"] == b"other validated bytes"
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")

    assert create_only.put_once(ExistingObject(), "final-key", b"other validated bytes", "image/png") is False


def test_explicit_unsupported_conditional_header_is_cached(monkeypatch, settings):
    monkeypatch.setattr(create_only, "_store_support", {})
    client = Mock()
    client.meta.service_model.operation_model.return_value.input_shape.members = {"IfNoneMatch": object()}
    client.put_object.side_effect = ClientError({
        "Error": {"Code": "InvalidRequest", "Message": "If-None-Match header is unsupported"},
    }, "PutObject")

    for key in ("first", "second"):
        with pytest.raises(create_only.ConditionalWriteUnsupported):
            create_only.put_once(client, key, b"image", "image/png")
    assert not create_only.supports_create_only(client)
    client.put_object.assert_called_once()


@pytest.mark.django_db
def test_unsupported_conditional_put_falls_back_to_copy_and_caches_store(monkeypatch, settings):
    settings.AWS_S3_ENDPOINT_URL = "https://legacy-s3.example.test"
    monkeypatch.setattr(create_only, "_store_support", {})
    space = make_space("finalization-copy-fallback")
    actor = make_member("finalization-copy-user", space)
    store = EvidenceStore()
    store.meta = Mock()
    store.meta.service_model.operation_model.return_value.input_shape.members = {"IfNoneMatch": object()}
    store.put_object = Mock(side_effect=ClientError(
        {"Error": {"Code": "NotImplemented"}, "ResponseMetadata": {"HTTPStatusCode": 501}},
        "PutObject",
    ))
    monkeypatch.setattr(storage, "_client", lambda: store)
    monkeypatch.setattr(storage, "validate_evidence_object", original_validator)

    for image in (png("blue"), png("red")):
        photo = make_issue_evidence(space, actor)
        staged_key = storage.staging_key(photo.object_key)
        store.seed(staged_key, image, "image/png")
        assert storage.finalize_upload(photo, settings.EVIDENCE_MAX_BYTES).size == len(image)
        assert store.objects[photo.object_key][0] == image
        assert staged_key not in store.objects
        assert AuditLog.objects.filter(action="evidence.upload_finalized", target_id=str(photo.pk)).count() == 1

    store.put_object.assert_called_once()
    assert store.put_object.call_args.kwargs["IfNoneMatch"] == "*"
    assert sum(operation == "copy" for operation, _ in store.calls) == 2


def test_failed_conditional_put_credentials_do_not_enable_copy(monkeypatch, settings):
    settings.AWS_S3_ENDPOINT_URL = "https://modern-s3.example.test"
    monkeypatch.setattr(create_only, "_store_support", {})
    client = Mock()
    client.put_object.side_effect = ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
    client.meta.service_model.operation_model.return_value.input_shape.members = {"IfNoneMatch": object()}

    with pytest.raises(storage.StorageUnavailable):
        create_only.put_once(client, "final-key", b"image", "image/png")
    assert create_only.supports_create_only(client)


@pytest.mark.django_db
@pytest.mark.parametrize("conditional", [True, False], ids=["conditional-put", "compatibility-copy"])
def test_replaced_claim_cannot_write_final_object(monkeypatch, settings, conditional):
    from apps.evidence.finalization import FinalizationInProgress, _claim, _promote_compatibly, _publish_validated
    from apps.evidence.models import EvidenceUploadFinalization

    space = make_space("finalization-before-publish")
    actor = make_member("finalization-before-publish-user", space)
    photo = make_issue_evidence(space, actor)
    old_token, _ = _claim(photo.pk)
    EvidenceUploadFinalization.objects.filter(evidence=photo).update(claim_token=uuid4())
    monkeypatch.setattr(create_only, "put_once", lambda *args: pytest.fail("stale claim wrote storage"))
    monkeypatch.setattr(storage, "copy_object", lambda *args: pytest.fail("stale claim copied into storage"))

    staged = b"test", storage.EvidenceValidationResult(size=4, content_type="image/png")
    with pytest.raises(FinalizationInProgress):
        if conditional:
            _publish_validated(photo, old_token, object(), staged, settings.EVIDENCE_MAX_BYTES)
        else:
            _promote_compatibly(photo, old_token, storage.staging_key(photo.object_key), settings.EVIDENCE_MAX_BYTES)

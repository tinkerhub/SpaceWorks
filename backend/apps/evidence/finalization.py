"""Exactly-once promotion of client-writable evidence staging objects."""

from datetime import timedelta
import time
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit import services as audit
from apps.evidence.models import EvidencePhoto, EvidenceUploadFinalization
from apps.evidence.quota import finalized_size_bytes, local_accounting_database_id


FINALIZATION_WAIT_SECONDS = 5
FINALIZATION_POLL_SECONDS = 0.05


class FinalizationInProgress(Exception):
    pass


def finalize_upload(evidence, max_bytes):
    """Validate staging first, then fence publication against expiry and claim takeover."""
    from apps.evidence import create_only, storage

    claim_token, completed = _claim(evidence.pk)
    if completed is not None:
        storage.delete_object(storage.staging_key(evidence.object_key))
        return completed
    if claim_token is None:
        recovered = _recover_or_wait(evidence, max_bytes)
        storage.delete_object(storage.staging_key(evidence.object_key))
        return recovered

    try:
        existing = _validated_or_none(storage, evidence.object_key, max_bytes)
        if existing is not None:
            result = existing
        else:
            staged_key = storage.staging_key(evidence.object_key)
            client = storage._client()
            if create_only.supports_create_only(client):
                staged = create_only.read_staged(client, staged_key, max_bytes)
                if staged is None:
                    _release_claim(evidence.pk, claim_token)
                    return None
                try:
                    result = _publish_validated(evidence, claim_token, client, staged, max_bytes)
                except create_only.ConditionalWriteUnsupported:
                    pass  # This store needs the compatibility copy below.
                else:
                    storage.delete_object(staged_key)
                    return result
            result = _promote_compatibly(evidence, claim_token, staged_key, max_bytes)
            if result is None:
                return None
            storage.delete_object(staged_key)
            return result
        result = _complete(evidence.pk, claim_token, result)
        storage.delete_object(storage.staging_key(evidence.object_key))
        return result
    except Exception:
        _release_claim(evidence.pk, claim_token)
        raise


def _promote_compatibly(evidence, claim_token, staged_key, max_bytes):
    from apps.evidence import storage

    if _validated_or_none(storage, staged_key, max_bytes) is None:
        _release_claim(evidence.pk, claim_token)
        return None
    with transaction.atomic():
        state = _lock_publish_claim(evidence, claim_token)
        if state.status == EvidenceUploadFinalization.Status.FINALIZED:
            return _result(state)
        # Copy is unconditional. Keep the claim locked through validation and
        # completion so a superseded worker cannot overwrite the final object.
        storage.copy_object(staged_key, evidence.object_key)
        try:
            result = _validated_or_none(storage, evidence.object_key, max_bytes)
        except storage.EvidenceObjectValidationError:
            storage.delete_object(evidence.object_key)
            raise
        if result is None:
            raise storage.StorageUnavailable("Final evidence object was not created.")
        return _complete(evidence.pk, claim_token, result)


def _publish_validated(evidence, token, client, staged, max_bytes):
    from apps.evidence import create_only, storage

    data, result = staged
    with transaction.atomic():
        state = _lock_publish_claim(evidence, token)
        if state.status == EvidenceUploadFinalization.Status.FINALIZED:
            return _result(state)
        if not create_only.put_once(client, evidence.object_key, data, result.content_type):
            result = _validated_or_none(storage, evidence.object_key, max_bytes)
            if result is None:
                raise storage.StorageUnavailable("Final evidence object was not found.")
        return _complete(evidence.pk, token, result)


def _lock_publish_claim(evidence, token):
    from apps.evidence.storage import EvidenceObjectValidationError

    if not lock_evidence_for_attachment(evidence.pk):
        raise EvidenceObjectValidationError("expired", "Evidence is expiring or has expired.")
    state = EvidenceUploadFinalization.objects.get(evidence=evidence)
    if state.status != EvidenceUploadFinalization.Status.FINALIZED and (
        state.status != EvidenceUploadFinalization.Status.PROMOTING or state.claim_token != token
    ):
        raise FinalizationInProgress("Evidence finalisation claim changed.")
    return state


def charge_storage_once(evidence, size, *, no_key=False):
    """Charge PUT-backed evidence once, at the consuming workflow's DB boundary."""
    if settings.STORAGE_PRESIGN_METHOD != "put":
        return

    from apps.makerspaces.limits import add_storage

    with transaction.atomic():
        state = EvidenceUploadFinalization.objects.select_for_update().get(
            evidence_id=evidence.pk,
        )
        validated_size = finalized_size_bytes(state)
        if not validated_size or type(size) is not int or size != validated_size:
            raise ValidationError(
                {"size_bytes": "Evidence size must match the positive finalised size."},
                code="invalid_evidence_size",
            )
        if state.quota_charged:
            return  # Legacy handled flags still cannot bypass journal validation.
        database_id = local_accounting_database_id()
        if not add_storage(evidence.makerspace, validated_size, no_key=no_key):
            return
        state.quota_charged = True
        state.save(update_fields=["quota_charged", "updated_at"])
        audit.record(
            None,
            "evidence.storage_charged",
            makerspace=evidence.makerspace,
            target=evidence,
            meta={
                "version": 1,
                "bytes": validated_size,
                "journal_version": state.updated_at.isoformat(),
                "accounting_database_id": database_id,
            },
        )


def _claim(evidence_id):
    """Claim promotion while briefly locking the immutable evidence row."""
    with transaction.atomic():
        EvidencePhoto.objects.select_for_update().get(pk=evidence_id)
        state, _ = EvidenceUploadFinalization.objects.select_for_update().get_or_create(
            evidence_id=evidence_id
        )
        if not lock_evidence_for_attachment(evidence_id, photo_already_locked=True):
            from apps.evidence.storage import EvidenceObjectValidationError

            raise EvidenceObjectValidationError(
                "expired",
                "Evidence is expiring or has expired under the retention policy.",
            )
        if state.status == EvidenceUploadFinalization.Status.FINALIZED:
            return None, _result(state)
        if state.status == EvidenceUploadFinalization.Status.PROMOTING:
            stale_after = max(settings.EVIDENCE_URL_TTL_SECONDS, 60)
            if state.updated_at > timezone.now() - timedelta(seconds=stale_after):
                return None, None
        token = uuid.uuid4()
        state.status = EvidenceUploadFinalization.Status.PROMOTING
        state.claim_token = token
        state.save(update_fields=["status", "claim_token", "updated_at"])
        return token, None


def lock_evidence_for_attachment(evidence_id, *, photo_already_locked=False):
    """Use the retention lock order and reject evidence already claimed for expiry."""
    from apps.evidence.models import EvidenceObjectRetentionState

    if not photo_already_locked:
        EvidencePhoto.objects.select_for_update().get(pk=evidence_id)
        EvidenceUploadFinalization.objects.select_for_update().filter(
            evidence_id=evidence_id
        ).first()
    state = EvidenceObjectRetentionState.objects.select_for_update().filter(
        evidence_id=evidence_id
    ).first()
    return state is None


def _recover_or_wait(evidence, max_bytes):
    from apps.evidence import storage

    deadline = time.monotonic() + FINALIZATION_WAIT_SECONDS
    while True:
        state = EvidenceUploadFinalization.objects.get(evidence_id=evidence.pk)
        if state.status == EvidenceUploadFinalization.Status.FINALIZED:
            return _result(state)
        final = _validated_or_none(storage, evidence.object_key, max_bytes)
        if final is not None and state.claim_token is not None:
            try:
                return _complete(evidence.pk, state.claim_token, final)
            except FinalizationInProgress:
                # The claim changed after we read it; wait for the current owner.
                pass
        if time.monotonic() >= deadline:
            raise FinalizationInProgress("Evidence finalisation is already in progress.")
        time.sleep(FINALIZATION_POLL_SECONDS)


def _validated_or_none(storage, object_key, max_bytes):
    try:
        result = storage.validate_evidence_object(object_key)
    except storage.EvidenceObjectValidationError as exc:
        if exc.code == "missing":
            return None
        raise
    if not (1 <= result.size <= max_bytes):
        raise storage.EvidenceObjectValidationError(
            "too_large", "Evidence object exceeds the size limit."
        )
    return result


def _complete(evidence_id, claim_token, result):
    with transaction.atomic():
        evidence = EvidencePhoto.objects.select_for_update().get(pk=evidence_id)
        state = EvidenceUploadFinalization.objects.select_for_update().get(
            evidence_id=evidence_id
        )
        if state.status == EvidenceUploadFinalization.Status.FINALIZED:
            return _result(state)
        if state.status != EvidenceUploadFinalization.Status.PROMOTING or state.claim_token != claim_token:
            raise FinalizationInProgress("Evidence finalisation claim changed.")
        if not lock_evidence_for_attachment(evidence_id, photo_already_locked=True):
            from apps.evidence.storage import EvidenceObjectValidationError

            raise EvidenceObjectValidationError(
                "expired", "Evidence is expiring or has expired under the retention policy.",
            )
        state.status = EvidenceUploadFinalization.Status.FINALIZED
        state.claim_token = None
        state.size_bytes = result.size
        state.content_type = result.content_type
        state.save(
            update_fields=[
                "status",
                "claim_token",
                "size_bytes",
                "content_type",
                "updated_at",
            ]
        )
        audit.record(
            None, "evidence.upload_finalized", makerspace=evidence.makerspace, target=evidence,
            meta={
                "before": {"status": EvidenceUploadFinalization.Status.PROMOTING},
                "after": {"status": state.status, "bytes": result.size, "content_type": result.content_type},
            },
        )
        return result


def _release_claim(evidence_id, claim_token):
    with transaction.atomic():
        EvidencePhoto.objects.select_for_update().get(pk=evidence_id)
        state = EvidenceUploadFinalization.objects.select_for_update().get(
            evidence_id=evidence_id
        )
        if (
            state.status == EvidenceUploadFinalization.Status.PROMOTING
            and state.claim_token == claim_token
        ):
            state.status = EvidenceUploadFinalization.Status.PENDING
            state.claim_token = None
            state.save(update_fields=["status", "claim_token", "updated_at"])


def _result(state):
    from apps.evidence.storage import EvidenceValidationResult

    return EvidenceValidationResult(
        size=state.size_bytes,
        content_type=state.content_type,
    )

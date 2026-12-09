"""Publish validated staging bytes with a destination precondition where supported."""

from threading import Lock
from urllib.parse import urlsplit

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

from apps.evidence.image_validation import image_mime_from_bytes


class ConditionalWriteUnsupported(Exception):
    pass


_store_support = {}
_first_write_lock = Lock()


def _store_key():
    return (
        settings.AWS_S3_ENDPOINT_URL, settings.AWS_S3_REGION_NAME,
        settings.AWS_STORAGE_BUCKET_NAME,
    )


def supports_create_only(client):
    model = getattr(getattr(client, "meta", None), "service_model", None)
    endpoint = urlsplit(settings.AWS_S3_ENDPOINT_URL or "").hostname or ""
    # The Supabase S3 compatibility contract only exposes conditional reads
    # and copy-source preconditions. Its ordinary PUT can replace a key.
    if _store_support.get(_store_key()) is False or endpoint.endswith(
        (".supabase.co", ".supabase.in", ".supabase.net")
    ):
        return False
    return model is not None and "IfNoneMatch" in model.operation_model("PutObject").input_shape.members


def read_staged(client, key, max_bytes):
    from apps.evidence.storage import (
        EvidenceObjectValidationError,
        EvidenceValidationResult,
        StorageUnavailable,
    )

    try:
        response = client.get_object(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=key)
        with response["Body"] as stream:
            data = stream.read(max_bytes + 1)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise StorageUnavailable from exc
    except (BotoCoreError, OSError) as exc:
        raise StorageUnavailable from exc
    if not data:
        raise EvidenceObjectValidationError("empty", "Evidence object is empty.")
    if len(data) > max_bytes:
        raise EvidenceObjectValidationError("too_large", "Evidence object exceeds the size limit.")
    mime = image_mime_from_bytes(data)
    if mime not in settings.EVIDENCE_ALLOWED_MIME:
        raise EvidenceObjectValidationError("invalid_image", "Evidence object is not a valid image.")
    return data, EvidenceValidationResult(size=len(data), content_type=mime)


def put_once(client, key, content, mime):
    store = _store_key()
    if store not in _store_support:
        with _first_write_lock:
            if store not in _store_support:
                written = _conditional_put(client, key, content, mime, store)
                _store_support[store] = True
                return written
    if not _store_support[store]:
        raise ConditionalWriteUnsupported
    return _conditional_put(client, key, content, mime, store)


def _conditional_put(client, key, content, mime, store):
    from apps.evidence.storage import StorageUnavailable

    try:
        client.put_object(
            Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=key, Body=content,
            ContentType=mime, IfNoneMatch="*",
        )
    except ClientError as exc:
        error = exc.response.get("Error", {})
        code = error.get("Code")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if status == 412 or code in {"412", "PreconditionFailed"}:
            return False
        message = (error.get("Message") or "").lower()
        if (
            status == 501 or code in {"NotImplemented", "UnsupportedOperation"}
            or (
                code in {"InvalidArgument", "InvalidRequest", "NotSupported"}
                and ("if-none-match" in message or "conditional" in message)
            )
        ):
            _store_support[store] = False
            raise ConditionalWriteUnsupported from exc
        raise StorageUnavailable from exc
    except BotoCoreError as exc:
        raise StorageUnavailable from exc
    return True

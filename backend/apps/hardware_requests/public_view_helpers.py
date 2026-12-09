"""Shared helpers for the public borrow-request surface.

Split out of `public_views.py` when it reached the repo's ~300-line hard ceiling. The
views keep their names and import from here; nothing else moved.
"""

import json
import uuid
from types import SimpleNamespace

from django.conf import settings
from django.utils.crypto import salted_hmac
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.audit_events import fingerprint
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.serializers import RequestSubmitResponseSerializer
from apps.hardware_requests.throttles import enforce_throttles as _enforce_throttles  # noqa: F401
from apps.inventory.models import InventoryProduct
from apps.makerspaces.platform import module_enabled
from apps.makerspaces.servability import servable_queryset


def _idempotency_fingerprint(request, *, principal=None):
    """The `Idempotency-Key` header, validated, as a fingerprint.

    Shared by both account-less branches: each needs a retry of an accepted
    submission to return the ORIGINAL request rather than create a second one, and
    two copies of this rule would be two chances to drift.
    """
    key = read_idempotency_key(request, required=principal is None)
    if key and principal is not None:
        return operation_fingerprint("account-key", f"{principal.pk}:{key}")
    return fingerprint(key) if key else ""


def read_idempotency_key(request, *, required=False):
    raw_key = request.headers.get("Idempotency-Key")
    if raw_key is None and not required:
        return ""
    idempotency_key = str(raw_key or "").strip()
    if not idempotency_key:
        raise ValidationError({"idempotency_key": "Provide a nonempty Idempotency-Key header."})
    if len(idempotency_key) > settings.ANONYMOUS_REQUEST_IDEMPOTENCY_KEY_MAX_LENGTH:
        raise ValidationError({
            "idempotency_key": "Ensure this header has no more than "
            f"{settings.ANONYMOUS_REQUEST_IDEMPOTENCY_KEY_MAX_LENGTH} characters.",
        })
    return idempotency_key


def _honeypot_response():
    decoy = SimpleNamespace(
        public_token=uuid.uuid4(),
        status=HardwareRequest.Status.PENDING_APPROVAL,
    )
    return Response(
        RequestSubmitResponseSerializer(decoy).data,
        status=status.HTTP_201_CREATED,
    )


def _signed_in_payload_fingerprint(data):
    canonical = {
        "items": sorted(data["items"], key=lambda item: item["product_id"]),
        "requested_for": data["requested_for"],
    }
    return operation_fingerprint("account-payload", json.dumps(canonical, sort_keys=True, separators=(",", ":")))


def operation_fingerprint(domain, value):
    return salted_hmac(f"spaceworks.hardware_request.{domain}", value, algorithm="sha256").hexdigest()


def _anonymous_payload_fingerprint(data):
    canonical = {
        "contact_email": data["contact_email"],
        "contact_name": data["contact_name"].strip(),
        "contact_phone": data.get("contact_phone", ""),
        "items": sorted(data["items"], key=lambda item: item["product_id"]),
        "requested_for": data["requested_for"],
    }
    return fingerprint(json.dumps(canonical, sort_keys=True, separators=(",", ":")))


def _honeypot_filled(payload):
    """True if the hidden anti-spam `website` field was populated. Real browsers never
    fill it; bots that auto-fill every field do. Read defensively from the raw payload."""
    try:
        value = payload.get("website", "")
    except AttributeError:
        return False
    return bool(str(value).strip())


def _requestable_products(product_ids, makerspace):
    return {
        product.pk: product
        for product in InventoryProduct.objects.filter(
            pk__in=product_ids,
            makerspace=makerspace,
            is_public=True,
            is_archived=False,
        )
    }


def _require_module(makerspace, module_key):
    if not module_enabled(makerspace, module_key):
        raise ValidationError({"module": f"{module_key} is disabled for this makerspace."})

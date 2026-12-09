from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.checkin import verification
from apps.checkin.identity import require_principal_account
from apps.checkin.matching import normalize
from apps.hardware_requests import notifications
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from apps.hardware_requests.self_checkout_standing import require_borrowing_standing
from apps.hardware_requests.workflow_errors import (
    AnonymousRequestIdempotencyConflict,
    AnonymousRequestOutstandingLimit,
    InvalidTransition,
    RequestValidationError,
)
from apps.makerspaces.guards import require_module
from apps.makerspaces.models import Makerspace
from apps.makerspaces.request_access import (
    anonymous_requests_allowed,
    checkin_requests_allowed,
)


@dataclass(frozen=True)
class RequesterSnapshot:
    """Identity captured on a request independently from its durable principal."""

    username: str
    name: str
    email: str
    phone: str
    contact_verified: bool
    # Upstream check-in provenance, on the `checked_in` policy only. The identity is
    # the durable principal; purpose and project are the operator-visible "what were
    # they here to do", which the request review card and the reports show.
    checkin_identity: object = None
    checkin_purpose: str = ""
    checkin_project_name: str = ""
    checkin_roster_binding: str = ""
    checkin_entry: object = None
    signed_in_user_id: int | None = None
    checkin_verification_started_at: datetime | None = None


def submit_request(
    makerspace,
    items,
    requested_for="",
    *,
    requester_principal,
    contact_snapshot,
    audit_actor,
    idempotency_key_fingerprint="",
    payload_fingerprint="",
):
    with transaction.atomic():
        from apps.encryption.write_fence import assert_mapped_write_allowed

        assert_mapped_write_allowed(makerspace.id)
        if not contact_snapshot.contact_verified:
            # Serialize the tenant ceiling with creation. A count followed by INSERT
            # without this lock lets concurrent requests all observe spare capacity.
            makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
            if contact_snapshot.checkin_identity is not None:
                requester_principal = require_borrowing_standing(requester_principal)
                require_principal_account(requester_principal, contact_snapshot.signed_in_user_id)
            existing = anonymous_idempotency_replay(
                makerspace,
                idempotency_key_fingerprint,
                payload_fingerprint,
                checkin_name=contact_snapshot.name if contact_snapshot.checkin_identity is not None else None,
            )
            if existing is not None:
                return existing
            require_module(makerspace, "request_workflow")
            if contact_snapshot.checkin_identity is not None:
                binding = verification.roster_binding(makerspace)
                if (
                    not checkin_requests_allowed(makerspace)
                    or binding != contact_snapshot.checkin_roster_binding
                ):
                    raise InvalidTransition("Check-in settings changed. Reload the page and try again.")
                verification.require_eligible_entry(makerspace, contact_snapshot.checkin_entry)
                verification.require_current_roster_revision(makerspace, contact_snapshot.checkin_verification_started_at)
            elif not anonymous_requests_allowed(makerspace):
                raise InvalidTransition("Request access changed. Reload the page and try again.")
            _enforce_anonymous_outstanding_limit(makerspace)
        else:
            makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
            requester_principal = require_borrowing_standing(requester_principal)
            require_module(makerspace, "request_workflow")
            if checkin_requests_allowed(makerspace):
                raise InvalidTransition("Check-in settings changed. Reload the page and try again.")
            if idempotency_key_fingerprint:
                existing = signed_in_idempotency_replay(
                    makerspace, requester_principal, idempotency_key_fingerprint, payload_fingerprint,
                )
                if existing is not None:
                    return existing

        request = HardwareRequest.objects.create(
            makerspace=makerspace,
            requester=requester_principal,
            requester_username=contact_snapshot.username,
            requester_name=contact_snapshot.name,
            requester_contact_email=contact_snapshot.email,
            requester_contact_phone=contact_snapshot.phone,
            requester_contact_verified=contact_snapshot.contact_verified,
            checkin_identity=contact_snapshot.checkin_identity,
            checkin_purpose=contact_snapshot.checkin_purpose,
            checkin_project_name=contact_snapshot.checkin_project_name,
            checkin_roster_binding=contact_snapshot.checkin_roster_binding,
            checkin_verified_at=(
                timezone.now() if contact_snapshot.checkin_identity is not None else None
            ),
            anonymous_idempotency_key_fingerprint=idempotency_key_fingerprint,
            anonymous_payload_fingerprint=payload_fingerprint,
            status=HardwareRequest.Status.PENDING_APPROVAL,
            requested_for=requested_for,
        )
        request_items = HardwareRequestItem.objects.bulk_create(
            [
                HardwareRequestItem(
                    request=request,
                    product=item["product"],
                    requested_quantity=item["quantity"],
                )
                for item in items
            ]
        )
        # Audit meta carries the POLICY, never the project name and never the mid or
        # a fingerprint of it. The sanitizer only recognises email/IP shapes, so
        # anything else here would sit in an append-only log forever, and a stable
        # per-person fingerprint would additionally make every request that person
        # ever submits permanently linkable. The detail lives on the request row,
        # which is purgeable. See `docs/INVARIANTS.md` on append-only PII.
        audit.record(
            audit_actor,
            "request.submitted",
            makerspace=makerspace,
            target=request,
            meta={
                "items": [
                    {"item_id": item.pk, "product_id": item.product_id, "requested": item.requested_quantity}
                    for item in request_items
                ],
                **({"request_access": "checked_in"} if contact_snapshot.checkin_identity is not None else {}),
            },
        )
        notifications.notify_request_submitted(request)
        return request


def anonymous_idempotency_replay(
    makerspace, key_fingerprint, payload_fingerprint, *, checkin_name=None,
):
    if not key_fingerprint:
        raise RequestValidationError("An Idempotency-Key header is required.")
    existing = HardwareRequest.objects.filter(
        makerspace=makerspace,
        requester_contact_verified=False,
        anonymous_idempotency_key_fingerprint=key_fingerprint,
        public_tool_loan__isnull=True,
    ).first()
    if existing is None:
        return None
    if existing.anonymous_payload_fingerprint != payload_fingerprint or (
        checkin_name is not None and (
            existing.checkin_identity_id is None
            or normalize(existing.requester_name) != normalize(checkin_name)
        )
    ):
        raise AnonymousRequestIdempotencyConflict(
            "This idempotency key was already used for a different request."
        )
    return existing


def signed_in_idempotency_replay(makerspace, principal, key_fingerprint, payload_fingerprint):
    existing = HardwareRequest.objects.filter(
        makerspace=makerspace, requester=principal, requester_contact_verified=True,
        public_tool_loan__isnull=True, anonymous_idempotency_key_fingerprint=key_fingerprint,
    ).first()
    if existing is not None and existing.anonymous_payload_fingerprint != payload_fingerprint:
        raise AnonymousRequestIdempotencyConflict(
            "This idempotency key was already used for a different request."
        )
    return existing


def _enforce_anonymous_outstanding_limit(makerspace):
    limit = settings.ANONYMOUS_REQUEST_OUTSTANDING_LIMIT
    outstanding = HardwareRequest.objects.filter(
        makerspace=makerspace,
        status=HardwareRequest.Status.PENDING_APPROVAL,
        requester_contact_verified=False,
    ).exclude(anonymous_idempotency_key_fingerprint="").count()
    if outstanding >= limit:
        raise AnonymousRequestOutstandingLimit(
            "This makerspace is not accepting more anonymous requests until "
            "pending requests are reviewed."
        )

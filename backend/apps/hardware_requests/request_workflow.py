from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.hardware_requests import notifications
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from apps.hardware_requests.workflow_errors import (
    AnonymousRequestIdempotencyConflict,
    AnonymousRequestOutstandingLimit,
    InvalidTransition,
    RequestValidationError,
    RequesterBlocked,
)
from apps.hardware_requests.workflow_utils import locked_request
from apps.inventory import availability
from apps.inventory.models import InventoryProduct
from apps.makerspaces.models import Makerspace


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
            makerspace = Makerspace.objects.select_for_update().get(pk=makerspace.pk)
            existing = anonymous_idempotency_replay(
                makerspace,
                idempotency_key_fingerprint,
                payload_fingerprint,
            )
            if existing is not None:
                return existing
            _enforce_anonymous_outstanding_limit(makerspace)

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
            checkin_verified_at=(
                timezone.now() if contact_snapshot.checkin_identity is not None else None
            ),
            anonymous_idempotency_key_fingerprint=idempotency_key_fingerprint,
            anonymous_payload_fingerprint=payload_fingerprint,
            status=HardwareRequest.Status.PENDING_APPROVAL,
            requested_for=requested_for,
        )
        HardwareRequestItem.objects.bulk_create(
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
            meta=(
                {"request_access": "checked_in"}
                if contact_snapshot.checkin_identity is not None
                else None
            ),
        )
        notifications.notify_request_submitted(request)
        return request


def anonymous_idempotency_replay(makerspace, key_fingerprint, payload_fingerprint):
    if not key_fingerprint:
        raise RequestValidationError("An Idempotency-Key header is required.")
    existing = HardwareRequest.objects.filter(
        makerspace=makerspace,
        anonymous_idempotency_key_fingerprint=key_fingerprint,
    ).first()
    if existing is None:
        return None
    if existing.anonymous_payload_fingerprint != payload_fingerprint:
        raise AnonymousRequestIdempotencyConflict(
            "This idempotency key was already used for a different request."
        )
    return existing


def _enforce_anonymous_outstanding_limit(makerspace):
    limit = settings.ANONYMOUS_REQUEST_OUTSTANDING_LIMIT
    outstanding = HardwareRequest.objects.filter(
        makerspace=makerspace,
        status=HardwareRequest.Status.PENDING_APPROVAL,
    ).exclude(anonymous_idempotency_key_fingerprint="").count()
    if outstanding >= limit:
        raise AnonymousRequestOutstandingLimit(
            "This makerspace is not accepting more anonymous requests until "
            "pending requests are reviewed."
        )


def accept_request(actor, request, accepted=None):
    with transaction.atomic():
        locked = locked_request(request)
        if locked.status != HardwareRequest.Status.PENDING_APPROVAL:
            raise InvalidTransition(
                f"Cannot accept hardware request with status {locked.status}."
            )

        items = list(locked.items.select_related("product").order_by("product_id"))
        # Product rows locked in pk order (reserve_for_request's order, so re-locking
        # there is a no-op): the archived check below must read the committed flag, or
        # an archive landing between the check and the reservation would slip through.
        products = {
            product.pk: product
            for product in InventoryProduct.objects.select_for_update()
            .filter(pk__in={item.product_id for item in items})
            .order_by("pk")
        }
        if accepted is not None:
            unknown = set(accepted) - {item.pk for item in items}
            if unknown:
                raise RequestValidationError(
                    "Accepted quantities reference items that are not in this request."
                )
        total = 0
        for item in items:
            # accepted is None => accept all (full). A provided map is authoritative:
            # an item not listed is declined (0), so an empty map accepts nothing.
            qty = (
                item.requested_quantity
                if accepted is None
                else int(accepted.get(item.pk, 0))
            )
            if qty < 0 or qty > item.requested_quantity:
                raise RequestValidationError(
                    "Accepted quantity must be between 0 and the requested quantity."
                )
            # Archived items are out of the lending catalogue (direct handout and
            # self-checkout refuse them too). Declining the line (0) is still allowed,
            # and a request accepted BEFORE the archive keeps issuing and returning:
            # only this pending -> accepted step is refused, so no reservation strands.
            product = products[item.product_id]
            if qty and product.is_archived:
                raise RequestValidationError(
                    f"{product.name} is archived. Set its line to 0 to decline it, "
                    "or unarchive the item before accepting."
                )
            item.accepted_quantity = qty
            item.save(update_fields=["accepted_quantity"])
            total += qty

        if total == 0:
            raise RequestValidationError(
                "Accept at least one unit, or reject the request instead."
            )

        # reserve_for_request now runs the individual-asset guard under its own
        # product row lock, so the check and the reservation can't race apart.
        availability.reserve_for_request(locked)

        locked.status = HardwareRequest.Status.ACCEPTED
        locked.accepted_by = actor
        locked.accepted_at = timezone.now()
        locked.save(
            update_fields=["status", "accepted_by", "accepted_at", "updated_at"]
        )
        audit.record(
            actor,
            "request.accepted",
            makerspace=locked.makerspace,
            target=locked,
            meta={"accepted": {item.pk: item.accepted_quantity for item in items}},
        )
        notifications.notify_request_accepted(locked)
        return locked


def reject_request(actor, request, reason):
    reason = str(reason or "").strip()
    if not reason:
        raise RequestValidationError("Rejection reason is required.")

    with transaction.atomic():
        locked = locked_request(request)
        if locked.status != HardwareRequest.Status.PENDING_APPROVAL:
            raise InvalidTransition(
                f"Cannot reject hardware request with status {locked.status}."
            )

        locked.status = HardwareRequest.Status.REJECTED
        locked.rejection_reason = reason
        locked.save(update_fields=["status", "rejection_reason", "updated_at"])
        audit.record(
            actor,
            "request.rejected",
            makerspace=locked.makerspace,
            target=locked,
            meta={"reason": reason},
        )
        notifications.notify_request_rejected(locked)
        return locked

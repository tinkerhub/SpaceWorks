from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.hardware_requests import notifications
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.request_submission import (
    RequesterSnapshot as RequesterSnapshot,
    anonymous_idempotency_replay as anonymous_idempotency_replay,
    signed_in_idempotency_replay as signed_in_idempotency_replay,
    submit_request as submit_request,
)
from apps.hardware_requests.workflow_errors import InvalidTransition, RequestValidationError
from apps.hardware_requests.workflow_utils import locked_request, locked_reviewed_request
from apps.inventory import availability
from apps.inventory.models import InventoryProduct


def accept_request(actor, request, accepted=None):
    with transaction.atomic():
        locked = locked_reviewed_request(request)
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
        stock = []
        reported_stock = availability.reserve_for_request(locked, balance_deltas=stock)
        if reported_stock is not None:
            stock = reported_stock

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
            meta={
                "accepted": {item.pk: item.accepted_quantity for item in items},
                "items": [
                    {"item_id": item.pk, "product_id": item.product_id, "reserved": item.accepted_quantity}
                    for item in items
                ],
                "stock": stock,
                "before": {"status": HardwareRequest.Status.PENDING_APPROVAL},
                "after": {"status": locked.status},
            },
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
            meta={
                "reason_recorded": True,
                "before": {"status": HardwareRequest.Status.PENDING_APPROVAL},
                "after": {"status": locked.status},
            },
        )
        notifications.notify_request_rejected(locked)
        return locked

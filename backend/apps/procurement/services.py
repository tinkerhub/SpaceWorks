from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.admin_api.permissions import active_user
from apps.admin_api.serializers_inventory import InventoryProductAdminCreateSerializer
from apps.admin_api.views_inventory import _assert_box_in_makerspace, _assert_category_in_makerspace
from apps.audit import services as audit
from apps.inventory import availability
from apps.inventory.models import InventoryProduct, TrackingMode
from apps.inventory.stock_audit import stock_snapshot
from apps.makerspaces.guards import require_module, require_module_locked
from apps.procurement import access
from apps.procurement.lifecycle import inventory_receipt_balance
from apps.procurement.models import ToBuyItem
from apps.procurement.receipt_replay import prior_receipt, receipt_fingerprint


# Procurement only receives quantity stock; the console form says the same thing.
INDIVIDUAL_RECEIVE_MESSAGE = (
    "Procurement receives quantity stock only. To receive into individually tracked units, "
    "add the item as quantity and convert it to units from the inventory item "
    "(Convert to individual units)."
)
MAX_RECEIVE_QUANTITY = 1_000_000
ARCHIVED_RECEIVE_MESSAGE = (
    "This item is archived. Unarchive it in Inventory first, or receive the stock as a new item."
)


class MoveMode:
    CREATE = "create"
    TOPUP = "topup"


class PrintingTarget:
    SPOOL = "spool"
    PRINTER = "printer"


def move_to_inventory(
    actor,
    item,
    *,
    mode,
    product_id=None,
    quantity,
    box_id=None,
    category_id=None,
    tracking_mode=None,
    is_public,
    public_availability_mode,
    show_public_count,
    public_self_checkout_enabled,
    name=None,
    description="",
    idempotency_key=None,
):
    with transaction.atomic():
        locked = _lock_move_item(actor, item, "staff_admin")
        quantity = _positive_quantity(quantity)
        fingerprint = None
        if idempotency_key is not None:
            fingerprint = receipt_fingerprint(
                mode=mode, product_id=product_id, quantity=quantity, box_id=box_id,
                category_id=category_id, tracking_mode=tracking_mode, is_public=is_public,
                public_availability_mode=public_availability_mode, show_public_count=show_public_count,
                self_checkout=public_self_checkout_enabled, name=name, description=description,
            )
        replay = prior_receipt(locked, idempotency_key)
        if replay is not None:
            if replay["fingerprint"] != fingerprint:
                raise ValidationError({"idempotency_key": "This key was used for a different delivery."})
            return _topup_product(locked, replay["product_id"])

        _assert_move_allowed(locked, ToBuyItem.Kind.HARDWARE)
        before_received = locked.inventory_received_quantity
        remaining, outstanding = inventory_receipt_balance(
            locked, quantity, key=idempotency_key, topup=mode == MoveMode.TOPUP, product_id=product_id,
        )

        if mode == MoveMode.CREATE:
            if tracking_mode == TrackingMode.INDIVIDUAL:
                raise ValidationError({"tracking_mode": INDIVIDUAL_RECEIVE_MESSAGE})
            product = _create_inventory_product(
                locked,
                box_id=box_id,
                category_id=category_id,
                tracking_mode=tracking_mode,
                is_public=is_public,
                public_availability_mode=public_availability_mode,
                show_public_count=show_public_count,
                public_self_checkout_enabled=public_self_checkout_enabled,
                name=name,
                description=description,
            )
        elif mode == MoveMode.TOPUP:
            product = _topup_product(locked, product_id)
        else:
            raise ValidationError({"mode": "Use create or topup."})

        product = InventoryProduct.objects.select_for_update().get(pk=product.pk)
        if product.tracking_mode == TrackingMode.INDIVIDUAL:
            raise ValidationError({"product_id": INDIVIDUAL_RECEIVE_MESSAGE})
        if product.is_archived:
            # Stock received into an archived item lands where no list, request form or
            # count shows it; the delivery would look like it never arrived.
            raise ValidationError({"product_id": ARCHIVED_RECEIVE_MESSAGE})
        stock_before = stock_snapshot(product)
        try:
            product = availability.adjust_quantities(
                product,
                delta_available=quantity,
                delta_damaged=0,
                delta_lost=0,
                reason=f"Received from to-buy #{locked.id}",
                actor=actor,
            )
        except availability.InsufficientStock as exc:
            raise ValidationError({"quantity": str(exc)}) from exc

        locked.inventory_received_quantity += quantity
        if locked.moved_to_inventory_at is None:
            # 1.0.0 treats this marker as a fence against any further stock posting.
            locked.moved_to_inventory_at = timezone.now()
        locked.resulting_product = product
        locked.save(update_fields=[
            "inventory_received_quantity", "moved_to_inventory_at", "resulting_product", "updated_at",
        ])
        audit.record(
            actor,
            "procurement.moved_to_inventory",
            makerspace=locked.makerspace,
            target=locked,
            meta={
                "item_id": locked.id,
                "product_id": product.id,
                "quantity": quantity,
                "mode": mode,
                "idempotency_key": str(idempotency_key) if idempotency_key is not None else None,
                "fingerprint": fingerprint,
                "ordered_quantity": before_received + remaining,
                "actual_unit_cost": str(locked.actual_unit_cost) if locked.actual_unit_cost is not None else None,
                "before": {
                    "received_quantity": before_received, "outstanding_quantity": remaining,
                    "stock": stock_before,
                },
                "after": {
                    "received_quantity": locked.inventory_received_quantity,
                    "outstanding_quantity": outstanding, "stock": stock_snapshot(product),
                },
            },
        )
        return product


def move_to_printing(actor, item, *, target, data):
    with transaction.atomic():
        # `machine_type` is deliberately NOT select_related here: it is nullable, so
        # Django emits a LEFT OUTER JOIN and Postgres refuses outright --
        # "FOR UPDATE cannot be applied to the nullable side of an outer join". The
        # attribute is read a few lines down and lazy-loads in one extra query, which is
        # free next to the writes this transaction already performs. `makerspace` is
        # non-nullable, so its INNER JOIN is fine to lock against.
        locked = _lock_move_item(actor, item, "printing")
        _assert_move_allowed(locked, ToBuyItem.Kind.PRINTING)
        from apps.machines.procurement import move_received_printing
        result = move_received_printing(
            locked.makerspace,
            actor,
            target=target,
            data=data,
            machine_type=locked.machine_type,
        )
        if target == PrintingTarget.SPOOL:
            locked.resulting_pool = result
            update_fields = ["moved_to_inventory_at", "resulting_pool", "updated_at"]
        elif target == PrintingTarget.PRINTER:
            locked.resulting_machine = result
            update_fields = ["moved_to_inventory_at", "resulting_machine", "updated_at"]
        else:
            raise ValidationError({"target": "Use spool or printer."})
        locked.moved_to_inventory_at = timezone.now()
        locked.save(update_fields=update_fields)
        audit.record(actor, "procurement.moved_to_printing", makerspace=locked.makerspace, target=locked, meta={"item_id": locked.id, "target": target, "result_id": result.id, "kernel": True})
        return result

def _lock_move_item(actor, admitted, destination_module):
    makerspace = require_module_locked(admitted.makerspace_id, "procurement", no_key=True)
    require_module(makerspace, destination_module)
    current_actor = User.objects.filter(pk=actor.pk).first()
    if not active_user(current_actor):
        raise PermissionDenied()
    item = get_object_or_404(
        access.scope_items(ToBuyItem.objects.select_for_update(), current_actor, makerspace.pk),
        pk=admitted.pk,
    )
    if not access.can_manage_kind(current_actor, makerspace.pk, item.kind):
        raise PermissionDenied()
    item.makerspace = makerspace
    return item


def _assert_move_allowed(item, expected_kind):
    if item.kind != expected_kind:
        raise ValidationError({"kind": f"Item must be {expected_kind}."})
    if item.status != ToBuyItem.Status.RECEIVED:
        raise ValidationError({"status": "Item must be received before it can be moved."})
    if expected_kind == ToBuyItem.Kind.PRINTING and item.moved_to_inventory_at is not None:
        raise ValidationError({"detail": "Already moved to inventory."})


def _positive_quantity(value):
    if type(value) is not int:
        raise ValidationError({"quantity": "Quantity must be a positive integer."})
    quantity = value
    if quantity < 1:
        raise ValidationError({"quantity": "Quantity must be at least 1."})
    if quantity > MAX_RECEIVE_QUANTITY:
        # The stock buckets are 32-bit: a typo must be a 400, not a database overflow.
        raise ValidationError({"quantity": f"Receive at most {MAX_RECEIVE_QUANTITY:,} at once."})
    return quantity


def _create_inventory_product(
    item,
    *,
    box_id,
    category_id,
    tracking_mode,
    is_public,
    public_availability_mode,
    show_public_count,
    public_self_checkout_enabled,
    name,
    description,
):
    payload = {
        "name": (name or "").strip(),
        "description": description or "",
        "box": box_id,
        "category": category_id,
        "tracking_mode": tracking_mode,
        "is_public": is_public,
        "public_availability_mode": public_availability_mode,
        "show_public_count": show_public_count,
        "public_self_checkout_enabled": public_self_checkout_enabled,
    }
    serializer = InventoryProductAdminCreateSerializer(data=payload)
    serializer.is_valid(raise_exception=True)
    _assert_box_in_makerspace(serializer.validated_data.get("box"), item.makerspace_id)
    _assert_category_in_makerspace(serializer.validated_data.get("category"), item.makerspace_id)
    return serializer.save(makerspace=item.makerspace)


def _topup_product(item, product_id):
    if not product_id:
        raise ValidationError({"product_id": "This field is required for topup."})
    try:
        return InventoryProduct.objects.select_related("makerspace").get(
            pk=product_id,
            makerspace_id=item.makerspace_id,
        )
    except InventoryProduct.DoesNotExist as exc:
        raise Http404() from exc


def stamp_status_change(item, actor, previous_status):
    """Record who ordered/received an item when its status moves; shared by API and admin."""
    updates = []
    now = timezone.now()
    if previous_status != item.status and item.status == ToBuyItem.Status.ORDERED and item.ordered_at is None:
        item.ordered_at = now
        item.purchaser = actor
        updates.extend(["ordered_at", "purchaser"])
    if previous_status != item.status and item.status == ToBuyItem.Status.RECEIVED and item.received_at is None:
        item.received_at = now
        updates.append("received_at")
        if item.purchaser_id is None:
            item.purchaser = actor
            updates.append("purchaser")
    if updates:
        item.save(update_fields=[*updates, "updated_at"])

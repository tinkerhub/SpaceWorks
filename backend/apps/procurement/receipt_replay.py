from hashlib import sha256
import json

from django.db import models
from django.db.models.functions import Cast, Coalesce
from django.db.models.fields.json import KeyTextTransform, KeyTransform

from apps.audit.models import AuditLog


def inventory_receipt_events(audit_model, *, makerspace_id, target_id):
    return audit_model.objects.filter(
        makerspace_id=makerspace_id, target_id=target_id,
        action="procurement.moved_to_inventory", target_type="procurement.tobuyitem",
    )


def keyed_inventory_receipts(makerspace_id, target_id):
    return inventory_receipt_events(
        AuditLog, makerspace_id=makerspace_id, target_id=target_id,
    ).filter(meta__has_key="idempotency_key").exclude(meta__idempotency_key=None).order_by("-pk")


def inventory_outstanding_quantity(item):
    if item.kind != item.Kind.HARDWARE:
        return 0
    if not item.inventory_received_quantity:
        # A 1.0.0 receipt closes the order, including rows with no surviving receipt event.
        return 0 if item.moved_to_inventory_at else item.quantity
    pending = getattr(item, "posted_outstanding_quantity", None)
    if pending is None:
        pending = keyed_inventory_receipts(item.makerspace_id, str(item.pk)).values_list(
            "meta__after__outstanding_quantity", flat=True,
        ).first()
    return pending if type(pending) is int and pending > 0 else 0


def posted_outstanding_expression():
    latest = keyed_inventory_receipts(
        models.OuterRef("makerspace_id"), Cast(models.OuterRef("pk"), models.CharField()),
    ).values("meta__after__outstanding_quantity")[:1]
    return Coalesce(models.Subquery(latest), models.Value(0, output_field=models.JSONField()))


def legacy_receipt_quantity(events):
    # Validate before casting audit JSON. 1.0.0 recorded an integer from 1 through 1,000,000.
    return events.filter(
        ~models.Q(meta__has_key="idempotency_key") | models.Q(meta__idempotency_key=None),
        meta__has_key="quantity",
    ).alias(
        quantity_type=models.Func(
            KeyTransform("quantity", "meta"), function="jsonb_typeof", output_field=models.CharField(),
        ),
    ).annotate(
        quantity_text=KeyTextTransform("quantity", "meta"),
    ).filter(
        quantity_type="number", quantity_text__regex=r"^([1-9][0-9]{0,5}|1000000)$",
    ).order_by("pk").annotate(
        received_quantity=Cast("quantity_text", models.IntegerField()),
    ).values("received_quantity")


def correlated_inventory_receipt_events(audit_model):
    return inventory_receipt_events(
        audit_model, makerspace_id=models.OuterRef("makerspace_id"),
        target_id=Cast(models.OuterRef("pk"), models.CharField()),
    )


def uncounted_legacy_receipt():
    return models.Q(
        kind="hardware", inventory_received_quantity=0, moved_to_inventory_at__isnull=False,
    )


def annotate_inventory_receipts(queryset):
    old_receipts = legacy_receipt_quantity(correlated_inventory_receipt_events(AuditLog))
    return queryset.annotate(
        posted_outstanding_quantity=models.Case(
            models.When(kind="hardware", inventory_received_quantity__gt=0, then=posted_outstanding_expression()),
            default=models.Value(0, output_field=models.JSONField()),
        ),
        posted_received_quantity=models.Case(
            # An old writer may still have been finishing a receipt during the deploy backfill.
            models.When(uncounted_legacy_receipt(), then=Coalesce(models.Subquery(old_receipts[:1]), 0)),
            default=models.F("inventory_received_quantity"),
            output_field=models.IntegerField(),
        ),
    )


def receipt_fingerprint(**values):
    return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def prior_receipt(item, key):
    if key is None:
        return None
    return keyed_inventory_receipts(item.makerspace_id, str(item.pk)).filter(
        meta__idempotency_key=str(key),
    ).values_list("meta", flat=True).first()

"""Procurement receipt reconciliation and guarded document cleanup."""
from django.core.exceptions import FieldDoesNotExist
from django.db import models, router, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.document_storage_quota import proven_document_charge, release_charge_once
from apps.evidence.storage import StorageUnavailable
from apps.object_storage_lifecycle import storage_lifecycle
from apps.object_storage_references import private_key_in_use
from apps.procurement.models import ToBuyReceipt
from apps.procurement.receipt_replay import (
    correlated_inventory_receipt_events, legacy_receipt_quantity, uncounted_legacy_receipt,
)


def reconcile_legacy_receipt_quantities(*, using, apps=None, **kwargs):
    """Run even when migrate has no pending steps after an image-only rollback."""
    if apps is None:
        return  # Django flush also emits post_migrate, without a migration state.
    try:
        purchase = apps.get_model("procurement", "ToBuyItem")
        audit_log = apps.get_model("audit", "AuditLog")
        purchase._meta.get_field("inventory_received_quantity")
    except (LookupError, FieldDoesNotExist):
        return
    if not router.allow_migrate_model(using, purchase):
        return
    events = correlated_inventory_receipt_events(audit_log)
    receipts = legacy_receipt_quantity(events)
    items = purchase.objects.using(using)
    items.filter(uncounted_legacy_receipt(), models.Exists(receipts)).update(
        inventory_received_quantity=models.Subquery(receipts[:1]),
    )
    # Also fence early split receipts that already have a counter but lack the legacy marker.
    items.filter(
        models.Exists(events), kind="hardware",
        inventory_received_quantity__gt=0, moved_to_inventory_at__isnull=True,
    ).update(
        moved_to_inventory_at=models.Subquery(events.order_by("pk").values("created_at")[:1]),
    )


@receiver(post_delete, sender=ToBuyReceipt)
def delete_to_buy_receipt_object(sender, instance, origin=None, **kwargs):
    from apps.procurement import storage
    from apps.makerspaces.purge_cleanup import owns_cleanup

    makerspace_id = instance.to_buy_item.makerspace_id
    if owns_cleanup(makerspace_id) or not instance.object_key:
        return
    guard = getattr(origin, "_storage_guard", None) or getattr(instance, "_storage_guard", None)
    if guard is None:
        # Refuse the delete transaction. Acquiring a guard from post_delete would
        # invert row-lock order and would not protect the detachment boundary.
        raise StorageUnavailable
    guard.verify(makerspace_id)
    key = instance.object_key
    # Freeze target PK + incarnation before Django clears instance.pk.
    charge = proven_document_charge(instance, makerspace_id=makerspace_id)

    def delete_after_commit():
        with storage_lifecycle(makerspace_id, guard=guard):
            if not private_key_in_use(key):
                guard.verify(makerspace_id)
                if charge is None:
                    storage.delete_object(key)
                    return
                deleted = storage.delete_object(key, report_versions=True)
                if type(deleted) is not frozenset or not deleted:
                    return

                def verify_release():
                    guard.verify(makerspace_id)
                    if private_key_in_use(key):
                        raise StorageUnavailable

                verify_release()
                release_charge_once(charge, verify=verify_release)

    transaction.on_commit(delete_after_commit)

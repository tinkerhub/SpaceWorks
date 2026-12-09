from apps.audit.models import AuditLog


def removed_receipt_metadata(receipt):
    metadata = {"to_buy_item_id": receipt.to_buy_item_id}
    attach = AuditLog.objects.filter(
        makerspace_id=receipt.to_buy_item.makerspace_id,
        action="procurement.receipt_added",
        target_type=receipt._meta.label_lower, target_id=str(receipt.pk),
    ).values_list("meta", flat=True).first()
    if attach:
        size = attach.get("size_bytes", attach.get("bytes"))
        if type(size) is int and size > 0:
            metadata["size_bytes"] = size
    return metadata

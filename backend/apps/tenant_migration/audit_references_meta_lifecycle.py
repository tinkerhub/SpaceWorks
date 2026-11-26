"""AuditLog metadata references for unit conversion, retirement and handover/return audits.

Split from ``audit_references_meta`` to keep that file under the size ceiling. Every id
here names a tenant row that travels with the archive, so all are REMAP; list values
(``revoked_qr_ids``) are remapped item by item.
"""

from .audit_references_targets import AuditReference, AuditReferenceDisposition

R = AuditReferenceDisposition.REMAP


def _reference(model, *edges):
    return {edge: AuditReference(R, model) for edge in edges}


LIFECYCLE_AUDIT_META_REFERENCES = {
    **_reference(
        "inventory.InventoryProduct",
        ("asset.rejected_at_handover", "product_id"),
        ("asset.retired", "product_id"),
        ("request.item_rejected_at_handover", "product_id"),
    ),
    **_reference(
        "boxes.QrCode",
        ("asset.rejected_at_handover", "qr_id"),
        ("asset.retired", "revoked_qr_ids"),
        ("inventory.converted_to_quantity", "revoked_qr_ids"),
    ),
    **_reference(
        "hardware_requests.HardwareRequest",
        ("asset.rejected_at_handover", "request_id"),
        ("asset.settled_at_return", "request_id"),
        ("request.item_rejected_at_handover", "request_id"),
    ),
    **_reference(
        "hardware_requests.HardwareRequestItem",
        ("asset.rejected_at_handover", "request_item_id"),
        ("asset.settled_at_return", "request_item_id"),
    ),
    **_reference("hardware_requests.PublicToolLoan", ("asset.settled_at_return", "loan_id")),
    **_reference("inventory.InventoryAsset", ("qr.revoked", "asset_id")),
}

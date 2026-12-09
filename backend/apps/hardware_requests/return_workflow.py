from django.conf import settings
from django.db import IntegrityError, transaction

from apps.audit import services as audit
from apps.boxes.models import Box, BoxScan, CaptureSource, QrCode
from apps.evidence import storage
from apps.evidence.finalization import charge_storage_once, lock_evidence_for_attachment
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests import notifications
from apps.hardware_requests.models import (
    HardwareRequest,
    PublicToolLoan,
    ReturnEvent,
)
from apps.hardware_requests.return_helpers import (
    build_resolutions,
    finalize_return_status,
    flip_individual_asset_returns,
    write_accountability,
)
from apps.hardware_requests.return_labels import lock_reviewed_return_assets, lock_reviewed_return_labels
from apps.hardware_requests.stock_audit import product_changes, product_snapshot
from apps.hardware_requests.workflow_errors import (
    EvidenceNotUploaded,
    InvalidTransition,
    ReturnValidationError,
)
from apps.hardware_requests.workflow_utils import locked_request
from apps.inventory import availability


def return_items(
    actor, request, evidence_id, remark, box_code, resolutions, *,
    box_id=None, capture_source=CaptureSource.UNSPECIFIED,
):
    remark = str(remark or "").strip()
    if not remark:
        raise ReturnValidationError("Return remark is required.")

    evidence = _return_evidence(request, evidence_id)
    _require_returnable(request)
    try:
        finalized = storage.finalize_upload(evidence, settings.EVIDENCE_MAX_BYTES)
    except storage.EvidenceObjectValidationError as exc:
        if exc.code == "missing":
            raise EvidenceNotUploaded("Return evidence has not been uploaded.") from exc
        raise ReturnValidationError(
            "Return evidence is invalid or exceeds the size limit."
        ) from exc
    if finalized is None:
        raise EvidenceNotUploaded("Return evidence has not been uploaded.")

    with transaction.atomic():
        locked = locked_request(request)
        _require_returnable(locked)
        # Lock the evidence row + reject a photo already consumed by a direct-loan
        # return. ReturnEvent.evidence (OneToOne) already blocks reviewed-request
        # reuse; this shared row lock serializes against the direct-loan return
        # path, which has no DB constraint spanning the two tables.
        if not lock_evidence_for_attachment(evidence.pk):
            raise ReturnValidationError("Evidence has expired under the retention policy.")
        if PublicToolLoan.objects.filter(return_evidence=evidence).exists():
            raise ReturnValidationError("Return evidence has already been used.")
        # No-key maker locking preserves compatibility with audit/FK writes by
        # an acceptance that owns a product lock we are about to acquire.
        charge_storage_once(evidence, finalized.size, no_key=True)
        box = _matching_box(locked, box_code, box_id, capture_source)
        scan = (
            _record_scan(actor, locked, box, capture_source)
            if box is not None and capture_source != CaptureSource.LIST else None
        )
        validated_resolutions = build_resolutions(locked, resolutions)
        labels = lock_reviewed_return_labels(locked, validated_resolutions)
        lock_reviewed_return_assets(locked, validated_resolutions)

        previous_status = locked.status
        before = product_snapshot(
            locked.makerspace_id, {row["item"].product_id for row in validated_resolutions}, lock=True,
        )
        availability.return_items(locked, validated_resolutions)
        event = _create_event(actor, locked, box, evidence, remark)
        flip_individual_asset_returns(actor, locked, validated_resolutions, event, labels=labels)
        write_accountability(actor, locked, evidence, validated_resolutions)
        request_action = finalize_return_status(locked, actor)
        _audit_return(actor, locked, box, evidence, scan, request_action, {
            "return_event_id": event.pk,
            "capture_source": capture_source if box is not None else None,
            "scan_id": scan.pk if scan is not None else None,
            "before": {"status": previous_status},
            "after": {"status": locked.status},
            "items": [
                {
                    "item_id": row["item"].pk, "product_id": row["item"].product_id,
                    **{key: row[key] for key in ("returned", "damaged", "missing")},
                }
                for row in validated_resolutions
            ],
            "stock": product_changes(locked.makerspace_id, before),
        })
        notifications.notify_request_returned(locked)
        return locked


def _return_evidence(request, evidence_id):
    evidence = EvidencePhoto.objects.filter(
        pk=evidence_id,
        makerspace_id=request.makerspace_id,
        evidence_type=EvidencePhoto.EvidenceType.RETURN,
    ).first()
    if evidence is None:
        raise ReturnValidationError("Invalid return evidence.")
    return evidence


def _require_returnable(locked):
    if PublicToolLoan.objects.filter(
        request_id=locked.pk, makerspace_id=locked.makerspace_id
    ).exists():
        raise ReturnValidationError(
            "This loan must be returned through its public tool or direct loan return flow."
        )
    if locked.status not in {
        HardwareRequest.Status.ISSUED,
        HardwareRequest.Status.PARTIALLY_RETURNED,
    }:
        raise InvalidTransition(
            f"Cannot return hardware request with status {locked.status}."
        )


def _matching_box(locked, box_code, box_id, capture_source):
    if locked.assigned_box_id is None:
        if box_code or box_id is not None:
            raise ReturnValidationError("This loan has no assigned container; leave box_code blank.")
        return None
    if capture_source == CaptureSource.LIST:
        if box_code or box_id != locked.assigned_box_id:
            raise ReturnValidationError("Selected box does not match this loan.")
        box = Box.objects.filter(pk=box_id, makerspace_id=locked.makerspace_id).first()
        if box is None:
            raise ReturnValidationError("Selected box does not match this loan.")
        return box
    if box_id is not None:
        raise ReturnValidationError("A container selection requires list provenance.")
    if not box_code:
        raise ReturnValidationError("Scan the assigned container before returning this loan.")
    box = Box.objects.filter(makerspace=locked.makerspace, code=box_code).first()
    if box is None or box.pk != locked.assigned_box_id:
        raise ReturnValidationError("Scanned box does not match this loan.")
    qr = QrCode.objects.select_for_update().filter(payload=box_code).first()
    if qr is not None and (
        qr.makerspace_id != locked.makerspace_id
        or qr.target_type != QrCode.TargetType.BOX
        or qr.target_id != box.pk
    ):
        raise ReturnValidationError("Container label belongs to another target.")
    # Existing handovers remain returnable using the matching original label,
    # including a legacy Box.code or a label revoked after issue.
    return box


def _record_scan(actor, locked, box, capture_source):
    return BoxScan.objects.create(
        makerspace=locked.makerspace,
        box=box,
        request=locked,
        actor=actor,
        context=BoxScan.Context.RETURN,
        capture_source=capture_source,
    )

def _create_event(actor, locked, box, evidence, remark):
    try:
        return ReturnEvent.objects.create(
            request=locked,
            makerspace=locked.makerspace,
            box=box,
            evidence=evidence,
            remark=remark,
            actor=actor,
        )
    except IntegrityError as exc:
        raise ReturnValidationError("Evidence already used.") from exc


def _audit_return(actor, locked, box, evidence, scan, request_action, meta):
    audit.record(
        actor,
        request_action,
        makerspace=locked.makerspace,
        target=locked,
        meta=meta | {"box_id": box.pk if box is not None else None, "evidence_id": evidence.pk},
    )
    audit.record(
        actor,
        "evidence.attached",
        makerspace=locked.makerspace,
        target=evidence,
        meta={"request_id": locked.pk},
    )
    if scan is not None:
        audit.record(
            actor,
            "box.scanned",
            makerspace=locked.makerspace,
            target=scan,
            meta={"box_id": box.pk, "request_id": locked.pk, "capture_source": scan.capture_source},
        )

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.boxes.models import QrCode, QrScanEvent
from apps.evidence import storage
from apps.evidence.finalization import charge_storage_once, lock_evidence_for_attachment
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests.direct_loan_audit import record_item_logs
from apps.hardware_requests.direct_loan_settlement import (
    flip_direct_loan_assets,
    settle_departed_units,
)
from apps.hardware_requests.models import PublicToolLoan, ReturnEvent
from apps.hardware_requests.return_helpers import (
    build_resolutions,
    finalize_return_status,
    remaining_quantity,
    write_accountability,
)
from apps.hardware_requests.workflow_errors import (
    EvidenceNotUploaded,
    InvalidTransition,
    RequestValidationError,
    ReturnValidationError,
)
from apps.inventory import availability
from apps.inventory.models import TrackingMode


def return_direct_loan(
    loan,
    actor,
    evidence_id,
    notes,
    resolutions,
    *,
    qr_payload="",
):
    notes = str(notes or "").strip()
    if not notes:
        raise RequestValidationError("Return notes are required.")
    evidence = EvidencePhoto.objects.filter(
        pk=evidence_id,
        makerspace_id=loan.makerspace_id,
        evidence_type=EvidencePhoto.EvidenceType.RETURN,
    ).first()
    if evidence is None:
        raise RequestValidationError("Invalid return evidence.")
    if loan.status != PublicToolLoan.Status.CHECKED_OUT:
        raise InvalidTransition("Direct loan is not currently checked out.")

    finalized = validate_evidence_upload(evidence, label="Return")

    with transaction.atomic():
        locked = (
            PublicToolLoan.objects.select_for_update(of=("self",))
            .select_related("container", "makerspace", "request")
            .get(pk=loan.pk)
        )
        if locked.status != PublicToolLoan.Status.CHECKED_OUT:
            raise InvalidTransition("Direct loan is not currently checked out.")
        if not lock_evidence_for_attachment(evidence.pk):
            raise ReturnValidationError("Evidence has expired under the retention policy.")
        if (
            PublicToolLoan.objects.filter(return_evidence=evidence).exists()
            or ReturnEvent.objects.filter(evidence=evidence).exists()
        ):
            raise ReturnValidationError("Evidence already used.")
        charge_storage_once(evidence, finalized.size)
        return_qr = _return_scan_qr(locked, qr_payload)
        # Units staff already moved out of ISSUED are settled first (assets locked before
        # products), so the remaining count matches what the return form can resolve.
        settle_departed_units(actor, locked)
        event = _create_return_event(actor, locked, evidence, notes)
        outstanding = [
            item
            for item in locked.request.items.select_related("product").all()
            if remaining_quantity(item) > 0
        ]
        if outstanding:
            validated = build_resolutions(locked.request, resolutions)
            _require_full_resolution(locked.request, validated)
            availability.return_items(locked.request, validated)
            for resolution in validated:
                item = resolution["item"]
                if item.product.tracking_mode == TrackingMode.INDIVIDUAL:
                    flip_direct_loan_assets(actor, locked, item, resolution, event)
            write_accountability(actor, locked.request, evidence, validated)
        elif any(
            r.get("returned", 0) + r.get("damaged", 0) + r.get("missing", 0)
            + len(r.get("assets") or ())
            for r in resolutions
        ):
            # Nothing outstanding (e.g. a container-only handout) but the caller
            # sent resolutions — reject rather than silently ignore them.
            raise ReturnValidationError("This direct loan has no outstanding units to resolve.")
        request_action = finalize_return_status(locked.request, actor)

        locked.status = PublicToolLoan.Status.RETURNED
        locked.returned_at = timezone.now()
        locked.return_evidence = evidence
        locked.return_notes = notes
        try:
            with transaction.atomic():
                locked.save(
                    update_fields=[
                        "status",
                        "returned_at",
                        "return_evidence",
                        "return_notes",
                    ]
                )
        except IntegrityError as exc:
            raise ReturnValidationError("Evidence already used.") from exc
        if return_qr is not None:
            QrScanEvent.objects.create(
                makerspace=locked.makerspace,
                qr_code=return_qr,
                actor=actor,
                context=QrScanEvent.Context.RETURN,
                request=locked.request,
            )
        record_item_logs(
            actor, "admin_direct.returned", locked.makerspace, locked.request, locked
        )
        audit.record(
            actor,
            request_action,
            makerspace=locked.makerspace,
            target=locked.request,
            meta={
                "loan_id": locked.pk,
                "evidence_id": evidence.pk,
                "return_event_id": event.pk,
            },
        )
        audit.record(
            actor,
            "evidence.attached",
            makerspace=locked.makerspace,
            target=evidence,
            meta={"request_id": locked.request_id, "return_event_id": event.pk},
        )
        return locked


def _require_full_resolution(request, validated):
    resolved_by_item = {
        resolution["item"].pk: (
            resolution["returned"] + resolution["damaged"] + resolution["missing"]
        )
        for resolution in validated
    }
    for item in request.items.select_related("product").all():
        remaining = remaining_quantity(item)
        if remaining <= 0:
            continue
        if resolved_by_item.get(item.pk) != remaining:
            raise ReturnValidationError(
                "Direct loan returns must resolve every outstanding unit."
            )


def _create_return_event(actor, locked, evidence, notes):
    try:
        with transaction.atomic():
            return ReturnEvent.objects.create(
                request=locked.request,
                makerspace=locked.makerspace,
                box=locked.container,
                evidence=evidence,
                remark=notes,
                actor=actor,
            )
    except IntegrityError as exc:
        raise ReturnValidationError("Evidence already used.") from exc


def _return_scan_qr(loan, qr_payload):
    expected_ids = [int(qr_id) for qr_id in (loan.qr_ids or [])]
    qr_payload = str(qr_payload or "").strip()
    if not expected_ids and loan.container_id:
        container_qr = (
            QrCode.objects.select_for_update()
            .filter(
                makerspace=loan.makerspace,
                target_type=QrCode.TargetType.BOX,
                target_id=loan.container_id,
                status=QrCode.Status.ACTIVE,
            )
            .first()
        )
        if container_qr is not None:
            expected_ids = [container_qr.id]

    if expected_ids:
        if not qr_payload:
            raise RequestValidationError("Return QR scan is required.")
        qr = (
            QrCode.objects.select_for_update()
            .filter(pk__in=expected_ids, makerspace=loan.makerspace, payload=qr_payload)
            .first()
        )
        if qr is None:
            raise RequestValidationError("Scanned QR does not match this direct loan.")
        return qr

    if not qr_payload:
        return None
    qr = (
        QrCode.objects.select_for_update()
        .filter(
            makerspace=loan.makerspace,
            payload=qr_payload,
            status=QrCode.Status.ACTIVE,
        )
        .first()
    )
    if qr is None:
        raise RequestValidationError("QR code is not active for this makerspace.")
    return qr


def validate_evidence_upload(evidence, *, label):
    try:
        result = storage.finalize_upload(evidence, settings.EVIDENCE_MAX_BYTES)
    except storage.EvidenceObjectValidationError as exc:
        if exc.code == "missing":
            raise EvidenceNotUploaded(f"{label} evidence has not been uploaded.") from exc
        raise ReturnValidationError(
            f"{label} evidence is invalid or exceeds the size limit."
        ) from exc
    if result is None:
        raise EvidenceNotUploaded(f"{label} evidence has not been uploaded.")
    return result

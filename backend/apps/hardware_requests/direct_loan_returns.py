from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.boxes.models import QrCode, QrScanEvent
from apps.evidence import storage
from apps.evidence.finalization import charge_storage_once, lock_evidence_for_attachment
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests.direct_loan_audit import record_item_logs
from apps.hardware_requests.direct_loan_idempotency import direct_return_operation, direct_return_replayed
from apps.hardware_requests.direct_loan_settlement import (
    flip_direct_loan_assets,
    release_settled_holds,
    settle_departed_units,
    supports_partial_return,
)
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan, ReturnEvent
from apps.hardware_requests.return_helpers import (
    build_resolutions,
    finalize_return_status,
    remaining_quantity,
    write_accountability,
)
from apps.hardware_requests.stock_audit import product_changes, product_snapshot
from apps.hardware_requests.workflow_errors import (
    EvidenceNotUploaded,
    InvalidTransition,
    RequestValidationError,
    ReturnValidationError,
)
from apps.inventory import availability
from apps.inventory.models import TrackingMode
from apps.makerspaces.servability import is_servable


def return_direct_loan(
    loan,
    actor,
    evidence_id,
    notes,
    resolutions,
    *,
    qr_payload="",
    allow_partial=None,
    operation_key="",
):
    notes = str(notes or "").strip()
    if not notes:
        raise RequestValidationError("Return notes are required.")
    qr_payload = str(qr_payload or "").strip()
    legacy_payload = allow_partial is None and not operation_key
    allow_partial = bool(allow_partial)
    operation = direct_return_operation(operation_key, notes, qr_payload, resolutions, allow_partial)
    if direct_return_replayed(loan, actor, operation):
        return PublicToolLoan.objects.get(pk=loan.pk)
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
        if not is_servable(locked.makerspace, allow_archived=True):
            raise InvalidTransition("Makerspace is not available.")
        if direct_return_replayed(locked, actor, operation):
            return locked
        if locked.status != PublicToolLoan.Status.CHECKED_OUT:
            raise InvalidTransition("Direct loan is not currently checked out.")
        if not lock_evidence_for_attachment(evidence.pk):
            raise ReturnValidationError("Evidence has expired under the retention policy.")
        if (
            PublicToolLoan.objects.filter(return_evidence=evidence).exists()
            or ReturnEvent.objects.filter(evidence=evidence).exists()
        ):
            raise ReturnValidationError("Evidence already used.")
        charge_storage_once(evidence, finalized.size, no_key=True)
        return_qr = _return_scan_qr(locked, qr_payload, legacy_payload=legacy_payload)
        # Units staff already moved out of ISSUED are settled first (assets locked before
        # products), so the remaining count matches what the return form can resolve.
        previously_out = {
            item.pk: remaining_quantity(item) for item in locked.request.items.all()
        }
        if allow_partial and not supports_partial_return(locked):
            raise ReturnValidationError("This legacy direct loan requires full resolution because it has no unit ledger.")
        event = _create_return_event(actor, locked, evidence, notes)
        settle_departed_units(actor, locked, event)
        stock_before = product_snapshot(
            locked.makerspace_id, locked.request.items.values_list("product_id", flat=True), lock=True,
        )
        outstanding = [
            item
            for item in locked.request.items.select_related("product").all()
            if remaining_quantity(item) > 0
        ]
        outstanding_counts = {item.pk: remaining_quantity(item) for item in outstanding}
        validated = []
        if outstanding:
            validated = build_resolutions(locked.request, resolutions)
            if not allow_partial:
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

        loan_asset_ids = locked.asset_ids
        complete = locked.request.status != HardwareRequest.Status.PARTIALLY_RETURNED
        if complete:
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
        else:
            release_settled_holds(locked)
        scan_id = None
        if return_qr is not None:
            scan_id = QrScanEvent.objects.create(
                makerspace=locked.makerspace,
                qr_code=return_qr,
                actor=actor,
                context=QrScanEvent.Context.RETURN,
                request=locked.request,
            ).pk
        movement = _return_movements(previously_out, outstanding_counts, validated)
        record_item_logs(
            actor, "admin_direct.returned" if complete else "admin_direct.partially_returned",
            locked.makerspace, locked.request, locked,
            event={
                "evidence_id": evidence.pk, "return_event_id": event.pk, "scan_id": scan_id,
                "qr_id": return_qr.pk if return_qr is not None else None,
                "loan_asset_ids": loan_asset_ids,
            },
            resolutions=movement,
            stock=product_changes(locked.makerspace_id, stock_before, include_unchanged=True),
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
                **operation,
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


def _return_movements(previously_out, outstanding, validated):
    by_item = {row["item"].pk: row for row in validated}
    movement = {}
    for item_id, previous in previously_out.items():
        row = by_item.get(item_id, {})
        returned, damaged, missing = (row.get(key, 0) for key in ("returned", "damaged", "missing"))
        movement[item_id] = {
            "quantity": returned, "returned": returned, "damaged": damaged, "missing": missing,
            "departed_units_settled": previous - outstanding.get(item_id, 0),
            "delta_available": returned, "delta_issued": -(returned + damaged + missing),
            "delta_damaged": damaged, "delta_lost": missing,
        }
    return movement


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


def _return_scan_qr(loan, qr_payload, *, legacy_payload):
    expected_ids = expected_return_qr_ids(loan, lock=True, legacy_payload=legacy_payload)
    qr_payload = str(qr_payload or "").strip()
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
    if not legacy_payload:
        raise RequestValidationError("This direct loan has no matching QR label.")
    qr = QrCode.objects.select_for_update().filter(
        makerspace=loan.makerspace, payload=qr_payload, status=QrCode.Status.ACTIVE,
    ).first()
    if qr is None:
        raise RequestValidationError("QR code is not active for this makerspace.")
    return qr


def expected_return_qr_ids(loan, *, lock=False, legacy_payload=False):
    labels = QrCode.objects.filter(makerspace_id=loan.makerspace_id)
    if lock:
        labels = labels.select_for_update()
    recorded_ids = loan.qr_ids
    if not recorded_ids and loan.qr_code_id and not legacy_payload:
        recorded_ids = [loan.qr_code_id]
    if recorded_ids:
        existing_ids = list(labels.filter(pk__in=recorded_ids).order_by("pk").values_list("pk", flat=True))
        if existing_ids:
            # A known label remains usable for settlement after revocation.
            return existing_ids
    if not loan.container_id:
        return []
    return list(labels.filter(
        target_type=QrCode.TargetType.BOX,
        target_id=loan.container_id, status=QrCode.Status.ACTIVE,
    ).order_by("pk").values_list("pk", flat=True))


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

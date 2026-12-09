from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.boxes.models import CaptureSource
from apps.evidence import storage
from apps.evidence.finalization import charge_storage_once, lock_evidence_for_attachment
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests import notifications
from apps.hardware_requests.handover_boxes import (
    assignment_revision,
    assign_box as assign_box,
    clear_unissued_assignment as clear_unissued_assignment,
    lock_issue_box,
)
from apps.hardware_requests.handover_issue_helpers import (
    audit_broken_rejects,
    issue_individual_assets,
    split_broken_rejects,
    validate_issue_quantities,
)
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.stock_audit import product_changes, product_snapshot
from apps.hardware_requests.workflow_errors import (
    BoxUnavailable,
    EvidenceNotUploaded,
    InvalidTransition,
    RequestValidationError,
)
from apps.hardware_requests.workflow_utils import (
    constraint_name,
    locked_request,
    require_reviewed_borrower_standing,
)
from apps.inventory import availability
from apps.makerspaces.models import Makerspace


_UNSPECIFIED = object()


def issue_request(
    actor, request, evidence_id, remark="", asset_qr_payloads=None, rejects=None,
    *, issue_quantities=None, short_reason="",
    expected_box_id=_UNSPECIFIED, expected_assignment_revision=_UNSPECIFIED,
    box_code="", capture_source=CaptureSource.UNSPECIFIED,
):
    legacy_confirmation = (
        expected_box_id is _UNSPECIFIED and expected_assignment_revision is _UNSPECIFIED
        and not box_code and capture_source == CaptureSource.UNSPECIFIED
    )
    if expected_box_id is _UNSPECIFIED:
        expected_box_id = request.assigned_box_id
    if expected_assignment_revision is _UNSPECIFIED:
        expected_assignment_revision = assignment_revision(request)
    asset_qr_payloads = list(asset_qr_payloads or [])
    rejects_by_item, asset_rejects = split_broken_rejects(rejects)
    evidence = EvidencePhoto.objects.filter(
        pk=evidence_id,
        makerspace_id=request.makerspace_id,
        evidence_type=EvidencePhoto.EvidenceType.ISSUE,
    ).first()
    if evidence is None:
        raise RequestValidationError("Invalid issue evidence.")
    if request.status != HardwareRequest.Status.ACCEPTED:
        raise InvalidTransition(
            f"Cannot issue hardware request with status {request.status}."
        )

    try:
        finalized = storage.finalize_upload(evidence, settings.EVIDENCE_MAX_BYTES)
    except storage.EvidenceObjectValidationError as exc:
        if exc.code == "missing":
            raise EvidenceNotUploaded("Issue evidence has not been uploaded.") from exc
        raise RequestValidationError(
            "Issue evidence is invalid or exceeds the size limit."
        ) from exc
    if finalized is None:
        raise EvidenceNotUploaded("Issue evidence has not been uploaded.")

    with transaction.atomic():
        locked = locked_request(request)
        if locked.status != HardwareRequest.Status.ACCEPTED:
            raise InvalidTransition(
                f"Cannot issue hardware request with status {locked.status}."
            )
        if not lock_evidence_for_attachment(evidence.pk):
            raise RequestValidationError("Evidence has expired under the retention policy.")
        locked.makerspace = Makerspace.objects.select_for_update(no_key=True).get(
            pk=locked.makerspace_id
        )
        require_reviewed_borrower_standing(request, locked)
        # Promotion and byte validation happen before this domain transaction so its
        # request/evidence row locks never span S3 I/O. Quota remains charged at the
        # consuming workflow boundary and only for PUT-backed managed storage.
        charge_storage_once(evidence, finalized.size, no_key=True)
        revision = assignment_revision(locked)
        if (locked.assigned_box_id, revision) != (expected_box_id, expected_assignment_revision):
            raise InvalidTransition("The container assignment changed. Confirm the latest assignment before issuing.")
        if locked.assigned_box_id is not None:
            lock_issue_box(
                actor, locked, revision, box_code=box_code, capture_source=capture_source,
                legacy_confirmation=legacy_confirmation,
            )
        elif box_code:
            raise RequestValidationError("This request has no assigned container.")

        # Lock QR -> asset -> product, matching the self-checkout/direct-loan order
        # (those lock the QrCode first, then the product). Acquiring the asset/QR
        # locks before availability.issue_items() takes the InventoryProduct lock
        # avoids a lock-order inversion / deadlock across the handout flows.
        requested_counts = issue_quantities or {}
        rejected_units = issue_individual_assets(
            actor, locked, asset_qr_payloads, asset_rejects, requested_counts,
        )
        lines = validate_issue_quantities(
            locked, requested_counts, short_reason, rejects_by_item, rejected_units,
        )
        short_lines = [line for line in lines if line["released"]]
        before = product_snapshot(locked.makerspace_id, {line["product_id"] for line in lines}, lock=True)
        availability.issue_items(
            locked, rejects_by_item, rejected_units, issue_quantities=requested_counts,
        )
        previous_due = locked.return_due_at
        locked.issue_evidence = evidence
        locked.issue_remark = remark
        locked.issued_by = actor
        locked.issued_at = timezone.now()
        if locked.return_due_at is None:
            locked.return_due_at = locked.issued_at + timedelta(
                days=locked.makerspace.default_loan_days or 7
            )
        locked.status = HardwareRequest.Status.ISSUED
        try:
            locked.save(
                update_fields=[
                    "issue_evidence",
                    "issue_remark",
                    "issued_by",
                    "issued_at",
                    "return_due_at",
                    "status",
                    "updated_at",
                ]
            )
        except IntegrityError as exc:
            _raise_issue_conflict(exc)

        audit.record(
            actor,
            "evidence.attached",
            makerspace=locked.makerspace,
            target=evidence,
            meta={"request_id": locked.pk},
        )
        rejected = audit_broken_rejects(actor, locked, rejects_by_item, rejected_units)
        audit.record(
            actor,
            "request.issued",
            makerspace=locked.makerspace,
            target=locked,
            meta={
                "box_id": locked.assigned_box_id,
                "evidence_id": evidence.pk,
                "rejects": rejected,
                "items": lines,
                "stock": product_changes(locked.makerspace_id, before),
                "before": {"status": HardwareRequest.Status.ACCEPTED, "return_due_at": _iso(previous_due)},
                "after": {"status": locked.status, "return_due_at": _iso(locked.return_due_at)},
            },
        )
        for line in short_lines:
            audit.record(
                actor, "request.issued_short", makerspace=locked.makerspace, target=locked,
                meta={
                    "item_id": line["item_id"],
                    "accepted": line["accepted"],
                    "issued": line["issued"],
                    "released": line["released"],
                    "reason": short_reason.strip(),
                },
            )
        notifications.notify_request_issued(locked)
        return locked

def set_return_due(actor, request, return_due_at):
    with transaction.atomic():
        locked = locked_request(request)
        if locked.status not in {
            HardwareRequest.Status.ACCEPTED,
            HardwareRequest.Status.ISSUED,
            HardwareRequest.Status.PARTIALLY_RETURNED,
        }:
            raise InvalidTransition(
                f"Cannot set return due time for hardware request with status {locked.status}."
            )
        before = {
            "return_due_at": _iso(locked.return_due_at),
            "return_reminder_sent_at": _iso(locked.return_reminder_sent_at),
        }
        locked.return_due_at = return_due_at
        locked.return_reminder_sent_at = None
        locked.save(
            update_fields=["return_due_at", "return_reminder_sent_at", "updated_at"]
        )
        audit.record(
            actor,
            "request.return_due_updated",
            makerspace=locked.makerspace,
            target=locked,
            meta={
                "return_due_at": _iso(return_due_at),
                "before": before,
                "after": {"return_due_at": _iso(return_due_at), "return_reminder_sent_at": None},
            },
        )
        return locked


def _iso(value):
    return value.isoformat() if value else None


def _raise_issue_conflict(exc):
    constraint = constraint_name(exc)
    if constraint == "uniq_active_loan_per_box":
        raise BoxUnavailable("Box is already out on another loan.") from exc
    if constraint and "issue_evidence" in constraint:
        raise RequestValidationError("Evidence already used.") from exc
    raise InvalidTransition("Could not issue request due to a conflict.") from exc

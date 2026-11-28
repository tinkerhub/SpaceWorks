from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.boxes.models import Box, BoxScan
from apps.evidence import storage
from apps.evidence.finalization import charge_storage_once, lock_evidence_for_attachment
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests import notifications
from apps.hardware_requests.box_holding import holding_requests
from apps.hardware_requests.handover_issue_helpers import (
    audit_broken_rejects,
    issue_individual_assets,
    split_broken_rejects,
    validate_broken_rejects,
)
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.self_checkout_models import PublicToolLoan
from apps.hardware_requests.workflow_errors import (
    BoxUnavailable,
    BoxValidationError,
    EvidenceNotUploaded,
    InvalidTransition,
    RequestValidationError,
)
from apps.hardware_requests.workflow_utils import constraint_name, locked_request
from apps.inventory import availability
from apps.makerspaces.models import Makerspace


def assign_box(actor, request, box_code):
    with transaction.atomic():
        locked = locked_request(request)
        if locked.status != HardwareRequest.Status.ACCEPTED:
            raise InvalidTransition(
                f"Cannot assign box for hardware request with status {locked.status}."
            )

        box = Box.objects.select_for_update().filter(
            makerspace=locked.makerspace,
            code=box_code,
            is_active=True,
        ).first()
        if box is None:
            raise BoxValidationError("Unknown or inactive box.")

        _refuse_box_held_elsewhere(locked, box)
        if _active_public_container_loan_exists(box):
            raise BoxUnavailable("Box is already out on another loan.")

        locked.assigned_box = box
        locked.save(update_fields=["assigned_box", "updated_at"])
        scan = BoxScan.objects.create(
            makerspace=locked.makerspace,
            box=box,
            request=locked,
            actor=actor,
            context=BoxScan.Context.ISSUE,
        )
        audit.record(
            actor,
            "box.assigned",
            makerspace=locked.makerspace,
            target=locked,
            meta={"box_id": box.pk},
        )
        audit.record(
            actor,
            "box.scanned",
            makerspace=locked.makerspace,
            target=scan,
            meta={"box_id": box.pk, "request_id": locked.pk},
        )
        return locked


def clear_unissued_assignment(request):
    """Caller holds the request lock; take any box lock BEFORE product locks.

    Only the request's assignment is released. Physical box state and immutable
    scans remain untouched, and a later reservation refusal rolls this write back.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("clear_unissued_assignment requires transaction.atomic().")
    if (
        request.status != HardwareRequest.Status.ACCEPTED
        or request.issued_at is not None
        or request.issued_by_id is not None
        or request.issue_evidence_id is not None
    ):
        raise InvalidTransition("Only an accepted, unissued assignment can be cleared.")
    previous_box_id = request.assigned_box_id
    if previous_box_id is not None:
        box = Box.objects.select_for_update().get(pk=previous_box_id)
        if box.makerspace_id != request.makerspace_id:
            raise InvalidTransition("Assigned box belongs to another makerspace.")
        request.assigned_box = None
        request.save(update_fields=["assigned_box", "updated_at"])
    return previous_box_id


def issue_request(actor, request, evidence_id, remark="", asset_qr_payloads=None, rejects=None):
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
        # Promotion and byte validation happen before this domain transaction so its
        # request/evidence row locks never span S3 I/O. Quota remains charged at the
        # consuming workflow boundary and only for PUT-backed managed storage.
        charge_storage_once(evidence, finalized.size, no_key=True)
        if locked.assigned_box_id:
            if not BoxScan.objects.filter(
                request=locked,
                box_id=locked.assigned_box_id,
                context=BoxScan.Context.ISSUE,
            ).exists():
                raise RequestValidationError("Box scan required before issue.")
            assigned_box = Box.objects.select_for_update().get(pk=locked.assigned_box_id)
            if _active_public_container_loan_exists(assigned_box):
                raise BoxUnavailable("Box is already out on another loan.")

        # Lock QR -> asset -> product, matching the self-checkout/direct-loan order
        # (those lock the QrCode first, then the product). Acquiring the asset/QR
        # locks before availability.issue_items() takes the InventoryProduct lock
        # avoids a lock-order inversion / deadlock across the handout flows.
        rejected_units = issue_individual_assets(
            actor, locked, asset_qr_payloads, asset_rejects
        )
        if rejects_by_item or rejected_units:
            validate_broken_rejects(locked, rejects_by_item, rejected_units)
        availability.issue_items(locked, rejects_by_item, rejected_units)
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
            meta={"return_due_at": return_due_at.isoformat() if return_due_at else None},
        )
        return locked


def _refuse_box_held_elsewhere(locked, box):
    """One request per box: refuse a box another open request still holds.

    Caller holds the box row lock, so two assignments of one box serialize here (every
    assignment comes through assign_box). Re-scanning the box a request already holds is
    not a new assignment, so a legacy shared pair from before this rule keeps working.
    Not a DB constraint for the same reason: those legacy pairs would violate it.
    """
    holders = holding_requests(box).exclude(pk=locked.pk)
    out_on_loan = holders.exclude(status=HardwareRequest.Status.ACCEPTED).values_list("pk", flat=True).first()
    if out_on_loan is not None:
        raise BoxUnavailable(f"Box is already out on another loan (request #{out_on_loan}).")
    if locked.assigned_box_id == box.pk:
        return
    reserved_by = holders.values_list("pk", flat=True).first()
    if reserved_by is not None:
        raise BoxValidationError(
            f"Box is already assigned to request #{reserved_by}. A box holds one request at "
            "a time: choose another box, or return or cancel that request first."
        )


def _active_public_container_loan_exists(box):
    return PublicToolLoan.objects.filter(
        makerspace=box.makerspace,
        container=box,
        status=PublicToolLoan.Status.CHECKED_OUT,
    ).exists()


def _raise_issue_conflict(exc):
    constraint = constraint_name(exc)
    if constraint == "uniq_active_loan_per_box":
        raise BoxUnavailable("Box is already out on another loan.") from exc
    if constraint and "issue_evidence" in constraint:
        raise RequestValidationError("Evidence already used.") from exc
    raise InvalidTransition("Could not issue request due to a conflict.") from exc

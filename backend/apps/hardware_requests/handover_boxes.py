from django.db import connection, transaction

from apps.audit import services as audit
from apps.boxes.models import Box, BoxScan, CaptureSource, QrCode
from apps.hardware_requests.box_holding import holding_requests
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.self_checkout_models import PublicToolLoan
from apps.hardware_requests.workflow_errors import (
    BoxUnavailable,
    BoxValidationError,
    RequestValidationError,
    InvalidTransition,
)
from apps.hardware_requests.workflow_utils import locked_request
from apps.makerspaces.models import Makerspace


def assign_box(actor, request, box_code="", *, box_id=None, capture_source=CaptureSource.UNSPECIFIED):
    with transaction.atomic():
        locked = locked_request(request)
        if locked.status != HardwareRequest.Status.ACCEPTED:
            raise InvalidTransition(
                f"Cannot assign box for hardware request with status {locked.status}."
            )

        locked.makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=locked.makerspace_id)
        boxes = Box.objects.filter(makerspace=locked.makerspace, is_active=True)
        if capture_source == CaptureSource.LIST and box_id is not None and not box_code:
            box_code = boxes.filter(pk=box_id).values_list("code", flat=True).first()
        elif not box_code or box_id is not None or capture_source == CaptureSource.LIST:
            raise BoxValidationError("Provide a scanned code or select one container.")
        qr = QrCode.objects.select_for_update().filter(payload=box_code).first()
        box = boxes.select_for_update().filter(code=box_code).first()
        if box is None:
            raise BoxValidationError("Unknown or inactive box.")
        if (
            qr is not None and (
                qr.status != QrCode.Status.ACTIVE
                or qr.makerspace_id != locked.makerspace_id
                or qr.target_type != QrCode.TargetType.BOX
                or qr.target_id != box.pk
            )
        ):
            raise BoxValidationError("Revoked or reassigned box label.")

        _refuse_box_held_elsewhere(locked, box)
        if active_public_container_loan_exists(box):
            raise BoxUnavailable("Box is already out on another loan.")
        selected = capture_source == CaptureSource.LIST
        if selected and BoxScan.objects.filter(
            request=locked, box=box, context=BoxScan.Context.ISSUE,
        ).exists():
            # 1.0.0 accepts any prior issue scan for this request and box. Require
            # a fresh physical scan when assigning one it could already accept.
            raise BoxValidationError("Scan or enter the label to assign this previously scanned container.")

        previous_box_id = locked.assigned_box_id
        locked.assigned_box = box
        locked.save(update_fields=["assigned_box", "updated_at"])
        scan = BoxScan.objects.create(
            makerspace=locked.makerspace,
            box=box,
            request=locked,
            actor=actor,
            context=BoxScan.Context.ASSIGNMENT if selected else BoxScan.Context.ISSUE,
            capture_source=capture_source,
        )
        audit.record(
            actor,
            "box.assigned",
            makerspace=locked.makerspace,
            target=locked,
            meta={"previous_box_id": previous_box_id, "box_id": box.pk, "assignment_revision": scan.pk},
        )
        audit.record(
            actor,
            "box.selected" if selected else "box.scanned",
            makerspace=locked.makerspace,
            target=scan,
            meta={"box_id": box.pk, "request_id": locked.pk, "capture_source": capture_source},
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


def active_public_container_loans(box, makerspace):
    return PublicToolLoan.objects.filter(
        makerspace=makerspace,
        container=box,
        status=PublicToolLoan.Status.CHECKED_OUT,
    )


def active_public_container_loan_exists(box):
    return active_public_container_loans(box, box.makerspace).exists()


def assignment_scans(**scope):
    return BoxScan.objects.filter(
        **scope, context__in=(BoxScan.Context.ISSUE, BoxScan.Context.ASSIGNMENT),
    ).order_by("-pk")


def assignment_revision(request):
    if request.assigned_box_id is None:
        return None
    if hasattr(request, "_assignment_revision"):
        return request._assignment_revision
    return assignment_scans(
        request=request, box_id=request.assigned_box_id,
    ).values_list("pk", flat=True).first()


def assignment_capture_source(request):
    if request.assigned_box_id is None:
        return None
    if hasattr(request, "_assignment_capture_source"):
        return request._assignment_capture_source
    return BoxScan.objects.filter(pk=assignment_revision(request)).values_list("capture_source", flat=True).first()


def lock_issue_box(actor, request, revision, *, box_code, capture_source, legacy_confirmation):
    if revision is None:
        raise RequestValidationError("Box scan required before issue.")
    assigned_source = BoxScan.objects.values_list("capture_source", flat=True).get(pk=revision)
    legacy_confirmation = legacy_confirmation and assigned_source == CaptureSource.UNSPECIFIED
    qr = None
    if not legacy_confirmation:
        code = Box.objects.filter(pk=request.assigned_box_id).values_list("code", flat=True).first()
        qr = QrCode.objects.select_for_update().filter(payload=code).first()
    box = Box.objects.select_for_update().get(pk=request.assigned_box_id)
    if box.makerspace_id != request.makerspace_id:
        raise RequestValidationError("Assigned box belongs to another makerspace.")
    if active_public_container_loan_exists(box):
        raise BoxUnavailable("Box is already out on another loan.")
    if legacy_confirmation:
        return  # The saved assignment is the confirmation used by 1.0.0.
    if not box.is_active:
        raise RequestValidationError("Assigned box is inactive. Scan an active replacement box.")
    if qr is not None and (
        qr.status != QrCode.Status.ACTIVE
        or qr.makerspace_id != request.makerspace_id
        or qr.target_type != QrCode.TargetType.BOX
        or qr.target_id != box.pk
    ):
        raise RequestValidationError("Assigned box label is revoked or reassigned.")
    if not box_code and assigned_source == CaptureSource.LIST:
        raise RequestValidationError("Scan or enter the label on the assigned container before issue.")
    if box_code:
        if box_code != box.code or capture_source not in (CaptureSource.CAMERA, CaptureSource.MANUAL):
            raise RequestValidationError("The verified label must match the assigned container.")
        scan = BoxScan.objects.create(
            actor=actor, request=request, makerspace=request.makerspace, box=box,
            context=BoxScan.Context.ISSUE, capture_source=capture_source,
        )
        audit.record(
            actor, "box.scanned", makerspace=request.makerspace, target=scan,
            meta={"box_id": box.pk, "request_id": request.pk, "capture_source": capture_source},
        )

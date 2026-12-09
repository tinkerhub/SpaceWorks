from collections import Counter
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.boxes.contents import container_subtree_ids as _container_subtree_ids
from apps.boxes.models import Box, QrCode, QrScanEvent
from apps.evidence.models import EvidencePhoto
from apps.evidence.finalization import charge_storage_once, lock_evidence_for_attachment
from apps.hardware_requests.stock_audit import product_changes
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.hardware_requests.direct_loan_audit import record_item_logs
from apps.hardware_requests.direct_loan_idempotency import (
    direct_issue_key, direct_issue_payload, direct_issue_replay,
)
from apps.hardware_requests.direct_loan_returns import (
    return_direct_loan as return_direct_loan,
    validate_evidence_upload,
)
from apps.hardware_requests.direct_loan_settlement import link_issued_assets
from apps.hardware_requests.self_checkout_helpers import (
    _checkout_target,
    _issue_product,
    _issued_request,
    _locked_qrs_for_payloads,
    _reject_overlapping_checkout_targets,
    _reviewed_request_holds_box,
)
from apps.hardware_requests.self_checkout_standing import require_borrowing_standing
from apps.hardware_requests.self_checkout_workflow import qr_has_active_loan
from apps.hardware_requests.workflow_errors import (
    InvalidTransition,
    RequestValidationError,
)
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.makerspaces.guards import require_feature, require_feature_locked
from apps.makerspaces.platform import module_enabled
from apps.makerspaces.servability import is_servable
from apps.presence.guard import (
    MemberPresenceRequired,
    require_active_account,
    require_active_member_presence,
)


def require_eligible_borrower(borrower, makerspace):
    """Membership, waiver and an open presence session only when `membership` is on.

    The same split the public borrow request makes (`public_views.RequestSubmitView`).
    Waivers and presence sessions are both recorded through member self-service, so
    with the community module off nobody can ever hold one: requiring them refused
    every handout on a check-in-mode or accounts-off space (the walk-in a staffer
    names at the counter could never qualify). The staffer handing the tool over is
    the presence witness there, and the borrower must still be an active, unrestricted
    account holding an active membership row (`_borrower_for_makerspace`).
    """
    if module_enabled(makerspace, "membership"):
        require_active_member_presence(borrower, makerspace)
    else:
        require_active_account(borrower, makerspace)


def issue_direct_loan(
    makerspace,
    actor,
    *,
    borrower,
    evidence_id,
    remark,
    qr_payloads,
    items,
    container_id=None,
    operation_key="",
):
    makerspace = require_feature(makerspace.pk, "inventory.self_checkout")
    if not is_servable(makerspace):
        raise RequestValidationError("Makerspace is not available.")
    require_eligible_borrower(borrower, makerspace)
    key = direct_issue_key(actor, operation_key)
    payload = direct_issue_payload(borrower, remark or "", qr_payloads, items, container_id) if key else ""
    existing = direct_issue_replay(makerspace, actor, key, payload)
    if existing is not None:
        return existing
    evidence = EvidencePhoto.objects.filter(
        pk=evidence_id,
        makerspace=makerspace,
        evidence_type=EvidencePhoto.EvidenceType.ISSUE,
    ).first()
    if evidence is None:
        raise RequestValidationError("Invalid issue evidence.")
    if container_id is None and not qr_payloads and not items:
        raise RequestValidationError("Provide qr_payloads, items, or a container.")
    finalized = validate_evidence_upload(evidence, label="Issue")
    with transaction.atomic():
        # Match public checkout: evidence, makerspace, then borrower standing.
        if not lock_evidence_for_attachment(evidence.pk):
            raise RequestValidationError("Evidence has expired under the retention policy.")
        makerspace = require_feature_locked(makerspace, "inventory.self_checkout", no_key=True)
        require_borrowing_standing(borrower, refusal=MemberPresenceRequired)
        if not is_servable(makerspace):
            raise RequestValidationError("Makerspace is not available.")
        require_eligible_borrower(borrower, makerspace)
        existing = direct_issue_replay(makerspace, actor, key, payload)
        if existing is not None:
            return existing
        if HardwareRequest.objects.filter(issue_evidence=evidence).exists():
            raise RequestValidationError("Evidence already used.")
        due_at = timezone.now() + timedelta(days=(makerspace.default_loan_days or 7))
        container = None
        if container_id is not None:
            container = (
                Box.objects.select_for_update()
                .filter(pk=container_id, makerspace=makerspace)
                .first()
            )
            if container is None:
                raise RequestValidationError("Container is not in this makerspace.")
            if not container.is_active:
                raise RequestValidationError("Container is not active.")
            # A physical container can only be out on one active handout at a time.
            # Explicit check gives a clean 409; the partial-unique constraint is the
            # race backstop (mirrors the per-QR active-loan guard).
            if PublicToolLoan.objects.filter(
                makerspace=makerspace,
                container=container,
                status=PublicToolLoan.Status.CHECKED_OUT,
            ).exists():
                raise InvalidTransition(
                    "That container is already out on another direct handout."
                )
            if _reviewed_request_holds_box(container):
                raise InvalidTransition(
                    "That container is assigned to an open request."
                )

        # A container-only handout (no QRs, no items) assigns an EMPTY vessel. If the box
        # - OR any child box nested under it - still holds available contents, a
        # container-only loan would walk them out the door while leaving them logically
        # AVAILABLE (re-loanable) - require explicit contents selection or empty it first.
        if container is not None and not qr_payloads and not items:
            subtree_ids = _container_subtree_ids(makerspace, container)
            has_contents = (
                InventoryProduct.objects.filter(
                    box_id__in=subtree_ids, is_archived=False, available_quantity__gt=0
                ).exists()
                or InventoryAsset.objects.filter(
                    box_id__in=subtree_ids, status=InventoryAsset.Status.AVAILABLE
                ).exists()
            )
            if has_contents:
                raise RequestValidationError(
                    "Container is not empty. Scan each individual unit's own QR and "
                    "select the container separately, or scan a quantity-only box QR. "
                    "Empty the container before assigning it on its own."
                )

        requester = borrower
        product_quantities = Counter()
        stock_before = {}
        asset_ids = []
        labels = []
        qrs = _locked_qrs_for_payloads(makerspace, qr_payloads)
        loan_container = container

        if len({qr.id for qr in qrs}) != len(qrs):
            raise InvalidTransition("The same QR code was scanned more than once.")
        _reject_overlapping_checkout_targets(qrs)
        charge_storage_once(evidence, finalized.size, no_key=True)
        for qr in qrs:
            if qr.target_type == QrCode.TargetType.BOX and container is not None:
                if container.id != qr.target_id:
                    raise InvalidTransition("Scanned box does not match the selected container.")
            if qr_has_active_loan(makerspace, qr):
                raise InvalidTransition("One scanned QR code is already checked out.")
            label, quantities, target_asset_ids, target_container = _checkout_target(
                qr, require_public=False, stock_before=stock_before
            )
            if target_container is not None:
                if loan_container is None:
                    loan_container = target_container
                elif loan_container.id != target_container.id:
                    raise InvalidTransition("Only one handout container can be checked out at a time.")
            labels.append(label)
            product_quantities.update(quantities)
            asset_ids.extend(target_asset_ids)

        for item in items:
            product = _manual_product(makerspace, item["product_id"])
            quantity = item["quantity"]
            _issue_product(product, quantity, stock_before=stock_before)
            product_quantities[product] += quantity
            labels.append(product.name)

        request = _issued_request(
            makerspace,
            requester,
            requester.username,
            dict(product_quantities),
            requester_name=requester.display_name,
            contact_email=requester.email,
            contact_phone=requester.phone,
            return_due_at=due_at,
            requested_for="Admin direct handout",
            issued_by=actor,
        )
        link_issued_assets(request, asset_ids)
        request.issue_evidence = evidence
        request.issue_remark = str(remark or "").strip()
        request.anonymous_idempotency_key_fingerprint = key
        request.anonymous_payload_fingerprint = payload
        request.save(update_fields=[
            "issue_evidence", "issue_remark", "updated_at",
            "anonymous_idempotency_key_fingerprint", "anonymous_payload_fingerprint",
        ])
        audit.record(
            actor,
            "evidence.attached",
            makerspace=makerspace,
            target=request,
            meta={"evidence_id": evidence.id, "type": evidence.evidence_type, "stage": "issue"},
        )
        try:
            with transaction.atomic():
                loan = PublicToolLoan.objects.create(
                    makerspace=makerspace,
                    qr_code=qrs[0] if qrs else None,
                    container=loan_container,
                    qr_ids=[qr.id for qr in qrs],
                    request=request,
                    requester=requester,
                    target_type="direct",
                    target_id=request.id,
                    target_label=", ".join(labels)[:200]
                    or (loan_container.label if loan_container else "Direct handout"),
                    asset_ids=asset_ids,
                    source=PublicToolLoan.Source.ADMIN_DIRECT,
                    due_at=due_at,
                )
        except IntegrityError as exc:
            raise InvalidTransition(
                "That container is already out on another direct handout."
            ) from exc
        scan_ids = [
            QrScanEvent.objects.create(
                makerspace=makerspace,
                qr_code=qr,
                actor=actor,
                context=QrScanEvent.Context.ISSUE,
                request=request,
            ).pk
            for qr in qrs
        ]
        record_item_logs(
            actor, "admin_direct.checked_out", makerspace, request, loan,
            stock=product_changes(makerspace.pk, stock_before),
            event={
                "scan_ids": scan_ids, "qr_ids": loan.qr_ids, "asset_ids": asset_ids,
                "evidence_id": evidence.pk,
            },
        )
        return loan


def _manual_product(makerspace, product_id):
    product = InventoryProduct.objects.select_for_update().filter(
        pk=product_id,
        makerspace=makerspace,
        is_archived=False,
    ).first()
    if product is None:
        raise RequestValidationError(
            "Manual product is not in this makerspace or is archived."
        )
    if product.tracking_mode == TrackingMode.INDIVIDUAL:
        raise RequestValidationError(
            "Individual-tracked products require scanned asset QR codes for handout."
        )
    return product

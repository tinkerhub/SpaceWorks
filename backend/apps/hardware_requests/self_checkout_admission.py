from django.db.models import Q

from apps.audit import services as audit
from apps.evidence.finalization import lock_evidence_for_attachment
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan, ReturnEvent
from apps.hardware_requests.workflow_errors import (
    RequesterBlocked,
    RequestValidationError,
    ReturnValidationError,
)
from apps.makerspaces.request_access import checkin_requests_allowed


def public_evidence(makerspace, requester, evidence_id, evidence_type):
    evidence = EvidencePhoto.objects.filter(
        pk=evidence_id,
        makerspace=makerspace,
        evidence_type=evidence_type,
        uploaded_by=requester,
    ).first()
    if evidence is None:
        raise RequestValidationError("Invalid evidence.")
    return evidence


def lock_unused_evidence(evidence, *, issue):
    if not lock_evidence_for_attachment(evidence.pk):
        error = RequestValidationError if issue else ReturnValidationError
        raise error("Evidence has expired under the retention policy.")
    if issue:
        if HardwareRequest.objects.filter(issue_evidence=evidence).exists():
            raise RequestValidationError("Evidence already used.")
        return
    if (
        PublicToolLoan.objects.filter(return_evidence=evidence).exists()
        or ReturnEvent.objects.filter(evidence=evidence).exists()
    ):
        raise ReturnValidationError("Evidence already used.")


def qr_has_active_loan(makerspace, qr):
    """Check both outstanding QR holds used by active loans.

    The first label occupies the unique `qr_code` FK and `qr_ids` covers additional
    labels. A partial direct return updates both while holding the QR row locks
    that callers of this check also acquire.
    """
    return (
        PublicToolLoan.objects.filter(
            makerspace=makerspace,
            status=PublicToolLoan.Status.CHECKED_OUT,
        )
        .filter(Q(qr_code=qr) | Q(qr_ids__contains=[qr.id]))
        .exists()
    )


def recheck_policy(makerspace, principal, *, current_user=None, returning=False):
    if principal is not None:
        principal.recheck(makerspace, current_user=current_user, returning=returning)
    elif checkin_requests_allowed(makerspace):
        raise RequesterBlocked("Check-in settings changed. Reload the page and try again.")


def audit_evidence(actor, loan, evidence):
    audit.record(
        actor, "evidence.attached", makerspace=loan.makerspace, target=evidence,
        meta={"request_id": loan.request_id, "loan_id": loan.pk},
    )


def require_loan_checkin_identity(loan, principal):
    if principal is None:
        return
    request = loan.request
    # Legacy loans may only have the borrower recorded. Current loans also bind the roster.
    if request.checkin_identity_id is not None and request.checkin_identity_id != principal.identity.pk:
        raise RequesterBlocked("This tool was checked out under a different check-in identity.")
    if request.checkin_roster_binding and request.checkin_roster_binding != principal.roster_binding:
        raise RequesterBlocked("This tool was checked out under a different check-in roster.")


def has_outstanding_public_loan(makerspace, borrower):
    return PublicToolLoan.objects.filter(
        makerspace=makerspace, requester=borrower,
        source=PublicToolLoan.Source.PUBLIC_SELF_CHECKOUT,
        status=PublicToolLoan.Status.CHECKED_OUT,
    ).exists()

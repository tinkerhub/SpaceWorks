from apps.audit import services as audit
from apps.hardware_requests.cancellation_workflow import cancel_request
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.handover_workflow import (
    assign_box,
    issue_request,
    set_return_due,
)
from apps.hardware_requests.request_workflow import (
    accept_request,
    reject_request,
    submit_request,
)
from apps.hardware_requests.return_workflow import return_items
from apps.hardware_requests.workflow_errors import (
    AnonymousRequestIdempotencyConflict,
    AnonymousRequestOutstandingLimit,
    BoxUnavailable,
    BoxValidationError,
    EvidenceNotUploaded,
    InvalidTransition,
    RequestValidationError,
    RequesterBlocked,
    ReturnValidationError,
)

__all__ = [
    "AnonymousRequestIdempotencyConflict",
    "AnonymousRequestOutstandingLimit",
    "BoxUnavailable",
    "BoxValidationError",
    "EvidenceNotUploaded",
    "InvalidTransition",
    "RequestValidationError",
    "RequesterBlocked",
    "ReturnValidationError",
    "accept_request",
    "cancel_request",
    "close_returned_with_issue",
    "assign_box",
    "issue_request",
    "reject_request",
    "return_items",
    "set_return_due",
    "submit_request",
]


def close_returned_with_issue(actor, locked, *, outcome):
    """RETURNED -> CLOSED_WITH_ISSUE: the one edge out of RETURNED.

    A public self-checkout return closes its request as RETURNED before staff have
    looked at a reported problem. When triage then confirms damaged or missing units,
    the request ends exactly where a staff return recording the same outcome would have
    put it. The caller holds the request row lock and has updated the item counters.
    """
    if locked.status != HardwareRequest.Status.RETURNED:
        raise InvalidTransition(
            f"Cannot close hardware request with status {locked.status} with an issue."
        )
    locked.status = HardwareRequest.Status.CLOSED_WITH_ISSUE
    locked.save(update_fields=["status", "updated_at"])
    audit.record(
        actor,
        "request.closed_with_issue",
        makerspace=locked.makerspace,
        target=locked,
        meta={
            "previous_status": HardwareRequest.Status.RETURNED,
            "outcome": outcome,
            "source": "problem_report_triage",
        },
    )
    return locked

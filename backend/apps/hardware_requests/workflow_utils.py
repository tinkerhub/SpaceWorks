from apps.hardware_requests.self_checkout_standing import require_borrowing_standing
from apps.hardware_requests.workflow_errors import InvalidTransition
from apps.hardware_requests.models import HardwareRequest


def constraint_name(exc):
    diag = getattr(getattr(exc, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def locked_request(request):
    # Nullable FKs must not be select_related under SELECT FOR UPDATE in Postgres.
    # of=("self",) locks only the request row: without it Postgres also takes FOR UPDATE
    # on the joined makerspace and requester rows, which blocks every concurrent insert
    # that references them (FK KEY SHARE) for the whole workflow transaction.
    return (
        HardwareRequest.objects.select_for_update(of=("self",))
        .select_related("makerspace", "requester")
        .get(pk=request.pk)
    )


def locked_reviewed_request(request):
    locked = locked_request(request)
    require_reviewed_borrower_standing(request, locked)
    return locked


def require_reviewed_borrower_standing(request, locked):
    """Recheck the borrower after acquiring the workflow's request and tenant locks."""
    anonymous = request.requester_id == request.makerspace.anonymous_requester_id
    if locked.requester_id != request.requester_id or (
        anonymous and locked.requester_id != locked.makerspace.anonymous_requester_id
    ):
        raise InvalidTransition("Request borrower changed; reload the request.")
    if not anonymous:
        require_borrowing_standing(locked.requester)

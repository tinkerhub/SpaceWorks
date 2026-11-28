"""Who may approve and apply a completed stocktake."""

from rest_framework.exceptions import PermissionDenied

from apps.accounts import rbac


def can_review_stocktake(actor, stocktake) -> bool:
    """Approve/apply authority for one stocktake (both steps use the same rule).

    A holder of manage_makerspace in the stocktake's makerspace (a Space Manager, or a
    superadmin where the makerspace is not hidden from them) may review it -- including
    a count they completed themselves. The owner chose self-approval over a two-person
    rule (2026-11): small spaces often have one Space Manager. Accountability stays in
    the record: `completed_by` and `approved_by` are both kept, and the approval audit
    entry names the completer beside the approving actor.
    """
    if actor is None:
        return False
    return rbac.can(actor, rbac.Action.MANAGE_MAKERSPACE, stocktake.makerspace_id)


def require_stocktake_reviewer(actor, stocktake):
    if not can_review_stocktake(actor, stocktake):
        raise PermissionDenied("Approving or applying this stocktake needs manage_makerspace.")

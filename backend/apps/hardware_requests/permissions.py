from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.accounts import rbac
from apps.accounts.models import User
from apps.makerspaces.origin_scope import staff_origin_scope_allows


def _active_authenticated(user):
    return bool(
        getattr(user, "is_authenticated", False)
        and user.is_active
        and user.access_status == User.AccessStatus.ACTIVE
        and not getattr(user, "must_change_password", False)
    )


class CanReviewRequest(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False

        return bool(
            rbac.makerspaces_for_action(user, rbac.Action.ACCEPT_REQUEST)
            or rbac.makerspaces_for_action(user, rbac.Action.REJECT_REQUEST)
        )


class CanViewHandoverQueue(BasePermission):
    """Active-loans queue: active staff who can issue or take returns somewhere.

    A return-only role needs the loans it may take back, so RETURN_REQUEST counts too.

    rbac.can() does not consider access_status, so a restricted/suspended staff user
    would otherwise pass a bare IsAuthenticated gate — this enforces active status too."""

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        return bool(rbac.makerspaces_for_actions(
            user, rbac.Action.ISSUE_REQUEST, rbac.Action.RETURN_REQUEST,
        ))


class CanViewRequestHistory(BasePermission):
    """Reviewers may cancel accepted requests without gaining active-loan access."""

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        return bool(rbac.makerspaces_for_actions(
            user, rbac.Action.ISSUE_REQUEST, rbac.Action.REJECT_REQUEST,
        ))


class CanViewAcceptedRequestQueue(CanViewRequestHistory):
    def has_permission(self, request, view):
        return super().has_permission(request, view) or CanAssignBox().has_permission(request, view)


class CanAssignBox(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        return bool(rbac.makerspaces_for_action(user, rbac.Action.ASSIGN_BOX))


class CanIssueRequest(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        return bool(rbac.makerspaces_for_action(user, rbac.Action.ISSUE_REQUEST))


class CanIssueDirectLoan(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        return bool(rbac.makerspaces_for_action(user, rbac.Action.ISSUE_DIRECT_LOAN))


class CanListDirectLoans(BasePermission):
    """Direct-handout list: issuing needs ISSUE_DIRECT_LOAN, reading also takes RETURN_REQUEST.

    A return-only role may take a handout back (`CanReturnDirectLoan`), so it must be able
    to see which handouts are out. Only the safe (read) methods widen; creating a handout
    on the same route still needs ISSUE_DIRECT_LOAN.
    """

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        if request.method in SAFE_METHODS:
            return bool(rbac.makerspaces_for_actions(
                user, rbac.Action.ISSUE_DIRECT_LOAN, rbac.Action.RETURN_REQUEST,
            ))
        return bool(rbac.makerspaces_for_action(user, rbac.Action.ISSUE_DIRECT_LOAN))


class CanReturnRequest(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user) or not staff_origin_scope_allows(request, view):
            return False
        return bool(rbac.makerspaces_for_action(user, rbac.Action.RETURN_REQUEST))


class CanReturnDirectLoan(BasePermission):
    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not _active_authenticated(user):
            return False
        return bool(rbac.makerspaces_for_action(user, rbac.Action.RETURN_REQUEST))

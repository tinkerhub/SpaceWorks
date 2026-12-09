"""Return-only sessions for RESTRICTED member accounts.

Owner decision (2026-11): restriction stops new borrowing, not giving hardware back, so a
RESTRICTED member may sign in -- but the session can only read the auth payload, read their
own hardware requests, keep a presence session (a self-checkout return requires one),
upload return evidence, return their OWN self-checkout loan and sign out. Every other route
answers 403 with the restriction error.

The gate is keyed on the account's CURRENT `access_status`, read on every request by
`SpaceWorksJWTAuthentication`, not on a token claim: a session minted while the member was
ACTIVE narrows the moment staff restrict them, and widens again the moment they are
restored, with no sign-out in between.

Not admitted: SUSPENDED and inactive accounts (refused everywhere, as before), and any
RESTRICTED account holding staff authority -- a restricted staffer gets no console and no
session at all, exactly as before. Native device grants also stay ACTIVE-only.
"""

from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import AllowAny

from apps.accounts.claim_route_types import AnonymousRead
from apps.accounts.models import User

RESTRICTED_DETAIL = "Account access is restricted."
RESTRICTED_CODE = "account_restricted"

# (url name, method) a restricted session reaches AS ITSELF. Each view still applies its
# own rules: the evidence URL admits a restricted caller only for `evidence_type=return`,
# the return view enforces loan ownership, photo, remark and audit, and the request
# history is the caller's own rows.
RETURN_ONLY_ROUTES = frozenset({
    ("auth-me", "GET"),
    ("auth-me", "HEAD"),
    ("auth-logout", "POST"),
    ("hardware_requests:own-requests", "GET"),
    ("hardware_requests:own-requests", "HEAD"),
    ("hardware_requests:public-tool-evidence-url", "POST"),
    ("hardware_requests:public-tool-return-access", "GET"),
    ("hardware_requests:public-tool-return-access", "HEAD"),
    ("hardware_requests:public-tool-return", "POST"),
    ("presence-start", "POST"),
    ("presence-current", "GET"),
    ("presence-current", "HEAD"),
    ("presence-end", "POST"),
})

# Served as if no bearer had been sent. Signing in again (to switch accounts) must not be
# refused merely because the SPA still holds the restricted access token.
ANONYMOUS_ROUTES = frozenset({("auth-login", "POST")})

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def is_restricted(user):
    return bool(
        user is not None
        and user.is_active
        and user.access_status == User.AccessStatus.RESTRICTED
    )


def holds_staff_authority(user):
    """Origin-independent: does this account hold any staff authority anywhere?

    Mirrors `services_social_login.assert_staff_authority` without its origin scoping, so
    a restricted staffer is refused on every site rather than only on their own one.
    """
    from apps.accounts import rbac
    from apps.makerspaces.models import MakerspaceMembership
    from apps.organizations.governance import has_any_governance

    if user.is_superuser or user.is_staff or user.role in (
        User.Role.SUPERADMIN,
        User.Role.SPACE_MANAGER,
    ):
        return True
    memberships = MakerspaceMembership.objects.filter(
        user=user, status="active"
    ).select_related("assigned_role")
    if any(rbac.actions_for_membership(row) for row in memberships):
        return True
    return bool(rbac.has_any_org_authority(user) or has_any_governance(user))


def return_only_sign_in_allowed(user):
    return bool(
        is_restricted(user)
        and not user.is_tenant_dump_stub
        and not holds_staff_authority(user)
    )


def may_hold_session(user):
    """Whether a browser session may be issued or refreshed for this account."""
    return bool(
        user is not None
        and not user.is_tenant_dump_stub
        and user.is_active
        and (
            user.access_status == User.AccessStatus.ACTIVE
            or return_only_sign_in_allowed(user)
        )
    )


def assert_sign_in_allowed(user):
    if user.access_status == User.AccessStatus.ACTIVE or return_only_sign_in_allowed(user):
        return
    raise AuthenticationFailed(RESTRICTED_DETAIL, code="access_denied")


def with_access_standing(user, payload):
    """Tell the client what this session can do, so it never has to guess from a 403."""
    payload["access_status"] = user.access_status
    payload["return_only"] = is_restricted(user)
    return payload


def restricted_request_is_anonymous(request):
    """Route a RESTRICTED account's bearer request.

    Returns False when the session may act as itself, True when the request is served
    anonymously (a public read, or signing in again), and raises the restriction 403 for
    everything else.
    """
    from apps.accounts.claim_routes import policy_for

    match = getattr(request, "resolver_match", None)
    view_name = getattr(match, "view_name", "") or ""
    method = (request.method or "").upper()
    route = (view_name, method)
    if route in RETURN_ONLY_ROUTES:
        return False
    if route in ANONYMOUS_ROUTES or isinstance(policy_for(view_name, method), AnonymousRead):
        return True
    if method in _SAFE_METHODS and _is_public_view(match):
        return True
    raise PermissionDenied({"detail": RESTRICTED_DETAIL, "code": RESTRICTED_CODE})


def _is_public_view(match):
    """A read of a view anyone may open is answered as the anonymous visitor sees it."""
    view_class = getattr(getattr(match, "func", None), "cls", None)
    permissions = getattr(view_class, "permission_classes", None)
    return bool(permissions) and all(permission is AllowAny for permission in permissions)

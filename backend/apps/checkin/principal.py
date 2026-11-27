"""Resolve the acting principal for public surfaces using the check-in policy.

The public roster is a presence filter, not authentication. Every calling surface
must sit behind a per-IP/per-account view throttle and check idempotency before
calling this seam, because fresh-roster verification here is the only
upstream-dependent step. The per-mid budget is charged HERE, after verification, so
a caller who knows only someone's public mid cannot spend that person's budget.
"""

from dataclasses import dataclass

from rest_framework.exceptions import ValidationError

from apps.checkin import identity, verification
from apps.checkin.throttles import CheckinMidThrottle, charge_verified_mid
from apps.makerspaces import request_access

__all__ = ["resolve_request_principal"]


@dataclass(frozen=True, slots=True)
class _RequestPrincipal:
    entry: object
    identity: object

    @property
    def user(self):
        """The local user that acts as this check-in principal."""
        return self.identity.user


def resolve_request_principal(
    makerspace,
    request,
    *,
    mid,
    typed_name,
    view,
    throttles=(CheckinMidThrottle,),
    allow_restricted=False,
):
    """Resolve a checked-in caller, or leave non-check-in policies unchanged.

    `allow_restricted` is for giving hardware BACK only (self-checkout return and its
    return-evidence upload): restriction stops new borrowing, not returns.
    """
    if not request_access.checkin_requests_allowed(makerspace):
        return None
    if mid is None:
        raise ValidationError({"checkin_mid": "This field is required."})
    if not isinstance(typed_name, str) or not typed_name.strip():
        raise ValidationError({"name": "This field is required."})

    entry = verification.verify(makerspace, mid=mid, typed_name=typed_name)
    charge_verified_mid(request, view, makerspace, mid, throttles)
    resolved_identity = identity.resolve_principal(
        makerspace, entry, allow_restricted=allow_restricted
    )
    return _RequestPrincipal(entry=entry, identity=resolved_identity)

"""Resolve the acting principal for public surfaces using the check-in policy.

The public roster is a presence filter, not authentication. Every calling surface
must sit behind a per-IP/per-account view throttle and check idempotency before
calling this seam, because fresh-roster verification here is the only
upstream-dependent step. The per-mid budget is charged HERE, after verification, so
a caller who knows only someone's public mid cannot spend that person's budget.
"""

from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone

from rest_framework.exceptions import ValidationError

from apps.checkin import identity, verification
from apps.checkin.errors import denied
from apps.checkin.throttles import CheckinMidThrottle, charge_verified_mid
from apps.makerspaces import request_access

__all__ = ["resolve_request_principal"]


@dataclass(frozen=True, slots=True)
class _RequestPrincipal:
    entry: object
    identity: object
    roster_binding: str
    signed_in_user_id: int | None
    verification_started_at: datetime | None = None

    def recheck(self, makerspace, *, current_user=None, returning=False):
        if (
            not request_access.checkin_requests_allowed(makerspace)
            or self.roster_binding != verification.roster_binding(makerspace)
        ):
            raise denied("not_checked_in", "Check-in settings changed. Reload the page and try again.")
        verification.require_eligible_entry(makerspace, self.entry)
        verification.require_current_roster_revision(makerspace, self.verification_started_at)
        if current_user is not None and not returning:
            identity.require_principal_account(current_user, self.signed_in_user_id)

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

    binding = verification.roster_binding(makerspace)
    verification_started_at = timezone.now()
    entry = verification.verify(makerspace, mid=mid, typed_name=typed_name)
    charge_verified_mid(request, view, makerspace, mid, throttles)
    signed_in_user_id = request.user.pk if request.user.is_authenticated else None
    resolved_identity = identity.resolve_principal(
        makerspace, entry, allow_restricted=allow_restricted, signed_in_user_id=signed_in_user_id,
        verified_binding=binding, verification_started_at=verification_started_at,
    )
    return _RequestPrincipal(
        entry=entry, identity=resolved_identity, roster_binding=binding,
        signed_in_user_id=signed_in_user_id,
        verification_started_at=verification_started_at,
    )

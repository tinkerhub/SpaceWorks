"""Budgets for unauthenticated check-in surfaces.

The lookup endpoint is the amplification surface: it is unauthenticated and each call
can cause an upstream fetch, so without its own budget a bot turns our public form
into a load generator aimed at a third party's API. It therefore gets a HARDER budget
than submit, and its own scopes -- the existing anonymous-request classes have FIXED
scopes, so putting them on a view with a different `throttle_scope` would silently
reuse the submit budget rather than create a new one.
"""

import hashlib

from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle

from apps.apiclients.throttling import MemberPrincipalRateThrottle
from apps.hardware_requests.throttles import _AnonymousIpThrottle, enforce_throttles


class CheckinLookupMemberThrottle(MemberPrincipalRateThrottle):
    """Apply the lookup scope only to signed-in member principals."""

    def get_cache_key(self, request, view):
        user = getattr(request, "user", None)
        if not getattr(user, "is_authenticated", False):
            return None
        return super().get_cache_key(request, view)


class CheckinLookupIpBurstThrottle(_AnonymousIpThrottle):
    scope = "checkin_lookup_ip_burst"


class CheckinLookupIpHourThrottle(_AnonymousIpThrottle):
    scope = "checkin_lookup_ip_hour"


class CheckinMidThrottle(SimpleRateThrottle):
    """Per-person budget, so one roster identity cannot flood from rotating IPs.

    Charged only by `charge_verified_mid`, AFTER the fresh roster has matched the typed
    name to this mid. Every mid is readable from the public roster, so a bucket charged
    before the match would let anyone exhaust a named person's budget from many IPs.
    The per-IP/per-account throttles on each view are what still stand in front of the
    upstream call.

    Keyed on a DIGEST of makerspace + mid, never the raw mid: cache keys reach
    Redis, `MONITOR`, and any operator with `KEYS *`, and the mid is the one
    directly-identifying value this feature handles. Hashing it costs nothing and
    keeps the identifier out of a store that has none of the protections the
    database column has.
    """

    scope = "checkin_mid"

    def get_cache_key(self, request, view):
        mid = getattr(request, "checkin_mid", None)
        makerspace_id = getattr(request, "checkin_makerspace_id", None)
        if mid is None or makerspace_id is None:
            return None
        digest = hashlib.sha256(f"checkin-mid:v1:{makerspace_id}:{mid}".encode()).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}


class CheckinMidUploadThrottle(CheckinMidThrottle):
    """Budget uploads separately because each is one step toward one submission.

    Without its own budget, a multi-file job can throttle itself out before its
    required final submission is able to finish.
    """

    scope = "checkin_mid_upload"


def charge_verified_mid(request, view, makerspace, mid, throttles=(CheckinMidThrottle,)):
    """Charge the per-person budget of a mid the roster has just VERIFIED.

    The mid is stamped onto the request rather than passed, because DRF throttles only
    receive `(request, view)`. Calling this before `verification.verify` succeeds
    re-opens the lockout described on `CheckinMidThrottle`.
    """
    request.checkin_mid = mid
    request.checkin_makerspace_id = makerspace.id
    enforce_throttles(request, view, throttles)


class CheckinHistoryMemberThrottle(MemberPrincipalRateThrottle):
    scope = "checkin_history_member"

    def allow_request(self, request, view):
        # Bypass ClientTierRateThrottle so signed callers stay in the history scope.
        return ScopedRateThrottle.allow_request(self, request, view)

    def get_cache_key(self, request, view):
        api_client = getattr(request, "api_client", None)
        if api_client is not None:
            return self.cache_format % {"scope": self.scope, "ident": f"client:{api_client.client_id}"}
        user = getattr(request, "user", None)
        if not getattr(user, "is_authenticated", False):
            return None
        return super().get_cache_key(request, view)


class CheckinHistoryIpBurstThrottle(_AnonymousIpThrottle):
    scope = "checkin_history_ip_burst"


class CheckinHistoryIpHourThrottle(_AnonymousIpThrottle):
    scope = "checkin_history_ip_hour"


class CheckinHistoryMidThrottle(CheckinMidThrottle):
    scope = "checkin_history_mid"


class CheckinMidReturnThrottle(CheckinMidThrottle):
    """Keep borrowing traffic from using up the budget for giving hardware back."""

    scope = "checkin_mid_return"

    def get_rate(self):
        return self.THROTTLE_RATES.get(self.scope, self.THROTTLE_RATES[CheckinMidThrottle.scope])


class CheckinMidReturnUploadThrottle(CheckinMidUploadThrottle):
    scope = "checkin_mid_return_upload"

    def get_rate(self):
        return self.THROTTLE_RATES.get(self.scope, self.THROTTLE_RATES[CheckinMidUploadThrottle.scope])

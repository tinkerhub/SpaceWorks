"""Independent abuse budgets for account-less hardware-request proposals."""

from rest_framework.exceptions import Throttled
from rest_framework.throttling import SimpleRateThrottle

from apps.accounts.audit_events import fingerprint


def enforce_throttles(request, view, throttle_types):
    """Charge throttles from inside a handler, once the key they need is known.

    Every class is charged even after one refuses, matching DRF's own `check_throttles`.
    """
    waits = []
    for throttle_type in throttle_types:
        throttle = throttle_type()
        if not throttle.allow_request(request, view):
            waits.append(throttle.wait())
    if waits:
        durations = [wait for wait in waits if wait is not None]
        raise Throttled(wait=max(durations) if durations else None)


class _AnonymousIpThrottle(SimpleRateThrottle):
    """Per-IP budget for ACCOUNT-LESS submissions only.

    Returning None for an authenticated caller is what lets these sit in the view's
    `throttle_classes` beside the member throttle: DRF applies every class on every
    request, and an authenticated member already has a per-principal budget. Without the
    skip, a makerspace behind one NAT would rate-limit its own signed-in members by the
    shared egress IP.
    """

    def get_cache_key(self, request, view):
        user = getattr(request, "user", None)
        if getattr(user, "is_authenticated", False):
            return None
        ident = self.get_ident(request)
        return None if not ident else self.cache_format % {
            "scope": self.scope,
            "ident": ident,
        }


class AnonymousRequestIpBurstThrottle(_AnonymousIpThrottle):
    scope = "anonymous_request_ip_burst"


class AnonymousRequestIpHourThrottle(_AnonymousIpThrottle):
    scope = "anonymous_request_ip_hour"


class AnonymousRequestEmailThrottle(SimpleRateThrottle):
    scope = "anonymous_request_email"

    def get_cache_key(self, request, view):
        email = str(getattr(request, "anonymous_contact_email", "") or "").strip().lower()
        if not email:
            return None
        # Cache keys are operational data at rest. The normalized email is never
        # embedded directly; this follows the password-reset/phone throttle pattern.
        return self.cache_format % {
            "scope": self.scope,
            "ident": fingerprint(email),
        }

"""Claim policies for routes mounted below ``/api/v1/public/``."""

from apps.accounts.claim_route_types import (
    AnonymousRead,
    Allowed,
    PUBLIC_TOKEN,
    ReadOnly,
    Refused,
    SLUG,
)


def _anonymous(name):
    return {
        (name, "GET"): AnonymousRead(),
        (name, "HEAD"): AnonymousRead(),
        (name, "OPTIONS"): AnonymousRead(),
    }


PUBLIC_CLAIM_ROUTES = {
    ("hardware_requests:own-requests", "GET"): Refused("Personal account history only"),
    ("hardware_requests:own-requests", "HEAD"): Refused("Personal account history only"),
    ("hardware_requests:own-requests", "OPTIONS"): AnonymousRead(),
    ("public-own-machine-service-requests", "GET"): Refused("Personal account history only"),
    ("public-own-machine-service-requests", "HEAD"): Refused("Personal account history only"),
    ("public-own-machine-service-requests", "OPTIONS"): AnonymousRead(),
    **_anonymous("public-machines"),
    **_anonymous("public-machine-service-types"),
    ("public-machine-service-upload", "POST"): Allowed(tenant=SLUG, audited=True),
    ("public-machine-service-upload", "OPTIONS"): AnonymousRead(),
    **_anonymous("public-machine-service-status"),
    ("public-machine-service-request-submit", "POST"): Allowed(
        tenant=SLUG, audited=True
    ),
    ("public-machine-service-request-submit", "OPTIONS"): AnonymousRead(),
    ("public-machine-service-request-eligibility", "GET"): ReadOnly(tenant=SLUG),
    ("public-machine-service-request-eligibility", "HEAD"): ReadOnly(tenant=SLUG),
    ("public-machine-service-request-eligibility", "OPTIONS"): AnonymousRead(),
    **_anonymous("public-printer-service-queues"),
    **_anonymous("public-printer-service-pools"),
    ("public-printer-service-upload", "POST"): Allowed(tenant=SLUG, audited=True),
    ("public-printer-service-upload", "OPTIONS"): AnonymousRead(),
    ("public-printer-service-request", "POST"): Allowed(tenant=SLUG, audited=True),
    ("public-printer-service-request", "OPTIONS"): AnonymousRead(),
    **_anonymous("public-printer-service-status"),
    **_anonymous("public-event-list"),
    # The organization directory is deployment-global read-only presentation; a walk-in
    # claim session reads it exactly like any anonymous visitor.
    **_anonymous("public-organization-detail"),
    **_anonymous("public-organization-events"),
    **_anonymous("public-event-calendar"),
    **_anonymous("public-event-calendar-feed"),
    ("public-event-register", "POST"): Allowed(
        tenant=PUBLIC_TOKEN, audited=True
    ),
    ("public-event-register", "OPTIONS"): AnonymousRead(),
    **_anonymous("public-event-feedback"),
    ("public-event-feedback", "POST"): Allowed(
        tenant=PUBLIC_TOKEN, audited=True
    ),
    **_anonymous("public-bookable-space-list"),
    **_anonymous("public-space-availability"),
    ("public-booking-submit", "POST"): Allowed(
        tenant=PUBLIC_TOKEN, audited=True
    ),
    ("public-booking-submit", "OPTIONS"): AnonymousRead(),
    ("public-booking-eligibility", "GET"): ReadOnly(tenant=PUBLIC_TOKEN),
    ("public-booking-eligibility", "HEAD"): ReadOnly(tenant=PUBLIC_TOKEN),
    ("public-booking-eligibility", "OPTIONS"): AnonymousRead(),
    ("presence-start", "POST"): Allowed(tenant=SLUG, audited=True),
    ("presence-start", "OPTIONS"): AnonymousRead(),
    ("presence-current", "GET"): ReadOnly(tenant=SLUG),
    ("presence-current", "HEAD"): ReadOnly(tenant=SLUG),
    ("presence-current", "OPTIONS"): AnonymousRead(),
    ("presence-end", "POST"): Allowed(tenant=SLUG, audited=True),
    ("presence-end", "OPTIONS"): AnonymousRead(),
    **_anonymous("v1:public-makerspaces"),
    **_anonymous("v1:public-inventory"),
    **_anonymous("v1:public-makerspace-stats"),
    **_anonymous("v1:public-inventory-categories"),
    **_anonymous("v1:public-inventory-detail"),
    ("public-membership-request", "POST"): Refused(
        "walk-ins cannot satisfy verified-email eligibility"
    ),
    ("public-membership-request", "OPTIONS"): AnonymousRead(),
    ("hardware_requests:request-submit", "POST"): Allowed(
        tenant=SLUG, audited=True
    ),
    ("hardware_requests:request-submit", "OPTIONS"): AnonymousRead(),
    ("hardware_requests:public-tool-evidence-url", "POST"): Allowed(
        tenant=SLUG, audited=True
    ),
    ("hardware_requests:public-tool-evidence-url", "OPTIONS"): AnonymousRead(),
    ("hardware_requests:public-tool-checkout", "POST"): Allowed(
        tenant=SLUG, audited=True
    ),
    ("hardware_requests:public-tool-checkout", "OPTIONS"): AnonymousRead(),
    ("hardware_requests:public-tool-return-access", "GET"): ReadOnly(tenant=SLUG),
    ("hardware_requests:public-tool-return-access", "HEAD"): ReadOnly(tenant=SLUG),
    ("hardware_requests:public-tool-return-access", "OPTIONS"): AnonymousRead(),
    ("hardware_requests:public-tool-return", "POST"): Allowed(
        tenant=SLUG, audited=True
    ),
    ("hardware_requests:public-tool-return", "OPTIONS"): AnonymousRead(),
    **_anonymous("hardware_requests:request-status"),
    # This POST is a read: it ignores presented claims, creates nothing, emits no audit
    # row, and only echoes matches for a name the caller already typed.
    ("checkin:lookup", "POST"): AnonymousRead(),
    ("checkin:lookup", "OPTIONS"): AnonymousRead(),
    ("checkin:history", "POST"): Refused(
        "Claim sessions cannot access check-in request history."
    ),
    ("checkin:history", "OPTIONS"): AnonymousRead(),
}

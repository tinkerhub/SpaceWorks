"""The `checked_in` branch of public borrow submission.

Its own module because `public_views.py` sits at the repo's ~300-line hard ceiling,
and the rule is to split before adding rather than after.

**Ordering is the security property here**, and it is the same discipline
`RequestSubmitView` documents for its anonymous branch: everything local and cheap
runs before the one expensive, externally-dependent step.

    IP throttle (charged by DRF in `initial()`)
      -> policy refusal
      -> honeypot
      -> serializer
      -> idempotency replay
      -> product validation
      -> FRESH roster verification      <-- the only upstream call
      -> per-mid throttle               <-- only once the name has matched the mid
      -> principal resolution
      -> workflow

The per-mid budget is charged after verification, never before: every mid is
readable from the public roster, so a bucket charged on an unverified mid lets
anyone lock a named person out from rotating IPs. The IP budget is what stands in
front of the upstream call.

Replay lookup precedes the upstream call deliberately: a legitimate retry of a
request we already accepted must still succeed after the person has checked out, and
must not fail merely because the roster is unreachable right now. Verifying first
would make a successful submission un-retryable the moment either changed.
"""

from collections.abc import Mapping

from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.audit_events import fingerprint
from apps.checkin import verification
from apps.checkin.config import checkin_config
from apps.checkin.identity import resolve_principal
from apps.checkin.throttles import charge_verified_mid
from apps.hardware_requests.request_workflow import RequesterSnapshot


def require_mid(data):
    mid = data.get("checkin_mid")
    if mid is None:
        raise ValidationError({"checkin_mid": "This field is required."})
    return mid


def payload_fingerprint(data, mid):
    """Idempotency payload identity for this branch.

    `mid` is part of it on purpose. Two people who share a display name would
    otherwise produce identical fingerprints for identical item lists, and one
    could replay the other's request -- returning them someone else's public token.
    """
    import json

    canonical = {
        "checkin_mid": mid,
        "requested_for": data.get("requested_for", ""),
        "items": sorted(
            (item["product_id"], item["quantity"]) for item in data["items"]
        ),
    }
    return fingerprint(json.dumps(canonical, sort_keys=True, separators=(",", ":")))


def verify_and_resolve(request, view, makerspace, *, mid, typed_name):
    """Fresh-roster verification, the per-person budget, then the durable principal."""
    # The principal and submission workflow reload the makerspace before writing.
    roster_binding = verification.roster_binding(makerspace)
    verification_started_at = timezone.now()
    entry = verification.verify(makerspace, mid=mid, typed_name=typed_name)
    charge_verified_mid(request, view, makerspace, mid)
    identity = resolve_principal(
        makerspace, entry, verified_binding=roster_binding, verification_started_at=verification_started_at,
        signed_in_user_id=request.user.pk if request.user.is_authenticated else None,
    )
    return entry, identity, roster_binding, verification_started_at


def snapshot(entry, identity, *, roster_binding, verification_started_at=None, signed_in_user_id=None):
    """Identity captured on the request.

    The CANONICAL roster name is stored, never the caller's spelling: matching is
    normalised (case, spacing), so "ada  example" matches and must not become the
    name a staffer reads off the review card.

    `contact_verified` stays False. The check-in match verifies PRESENCE, not contact
    details -- and setting it True would additionally route this submission around
    the anonymous idempotency and outstanding-limit path in `submit_request`.

    `checkin_purpose` stores the CONFIGURED canonical literal (this makerspace's
    resolved purpose) rather than the raw upstream string, so the column cannot
    drift into per-person free text if the gate is ever relaxed.
    """
    return RequesterSnapshot(
        username="",
        name=entry.name,
        email="",
        phone="",
        contact_verified=False,
        checkin_identity=identity,
        checkin_purpose=checkin_config(identity.makerspace).purpose,
        checkin_project_name=entry.project_name.strip(),
        checkin_roster_binding=roster_binding,
        checkin_entry=entry,
        signed_in_user_id=signed_in_user_id,
        checkin_verification_started_at=verification_started_at,
    )


MODE_CHANGED_CODE = "request_mode_changed"
MODE_CHANGED_DETAIL = "This makerspace changed how requests work. Reload the page."


def mode_changed_response(data, *, anonymous_submission, checkin_submission):
    """A typed 409 when the body was built for the OTHER account-less mode, else None.

    `checked_in` and `anyone` are switched by the operator at any time, and a visitor's
    open form keeps the shape of the mode it loaded under. Validated against the new
    mode, that stale body produced field errors for fields the form never showed
    ("contact_email: This field is required."), which no visitor can act on.

    Deliberately narrow, so a correct submission can never trip it: a body is only
    "the other mode's" when it carries that mode's identity field AND lacks this mode's
    own. An `anyone` submission with its contact email -- with or without stray fields --
    and a `checked_in` submission with its `checkin_mid` are untouched.
    """
    if not isinstance(data, Mapping):
        return None
    has_mid = data.get("checkin_mid") not in (None, "")
    has_contact = bool(str(data.get("contact_email") or "").strip())
    stale = (anonymous_submission and has_mid and not has_contact) or (
        checkin_submission and has_contact and not has_mid
    )
    if not stale:
        return None
    return Response(
        {"detail": MODE_CHANGED_DETAIL, "code": MODE_CHANGED_CODE},
        status=status.HTTP_409_CONFLICT,
    )

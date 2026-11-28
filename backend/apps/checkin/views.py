"""The public name-to-roster lookup.

Returns matches for a name the caller ALREADY typed -- never the roster. That
distinction is the privacy posture: the upstream roster is world-readable, so
echoing an entry the caller named discloses nothing new, whereas serving the list
would republish everyone in the building from our own domain.
"""

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.checkin import matching
from apps.checkin import client
from apps.checkin.client import CheckinUnavailable
from apps.checkin.config import checkin_config
from apps.checkin.eligibility import ELIGIBLE, REASON_SPACE, refusal_reason
from apps.checkin.serializers import (
    CheckinLookupRequestSerializer,
    CheckinMatchSerializer,
)
from apps.checkin.throttles import (
    CheckinLookupIpBurstThrottle,
    CheckinLookupIpHourThrottle,
    CheckinLookupMemberThrottle,
)
from apps.checkin.verification import unavailable_detail, unavailable_reason
from apps.hardware_requests.view_helpers import PUBLIC_ERROR_RESPONSES
from apps.makerspaces.lookup import get_public_makerspace
from apps.makerspaces.platform import feature_enabled, module_enabled
from apps.makerspaces.request_access import checkin_requests_allowed


def any_checkin_consumer(makerspace):
    """Whether any surface on this space would accept the identity a lookup confirms.

    The roster match is consumed by four submits: the borrow request (`request_workflow`),
    self-checkout (`inventory.self_checkout`), and the machine-service and printer-service
    requests (`machine_service`, `printing`). The lookup is only useful when at least one
    of them is on; with all of them off it refuses exactly as the borrow submit does.
    """
    return (
        module_enabled(makerspace, "request_workflow")
        or module_enabled(makerspace, "machine_service")
        or module_enabled(makerspace, "printing")
        or feature_enabled(makerspace, "inventory.self_checkout")
    )


class CheckinLookupView(APIView):
    permission_classes = [AllowAny]
    # Declared at class level so DRF charges them in `initial()`, BEFORE the handler
    # and before any upstream fetch -- the same discipline `RequestSubmitView`
    # documents at length. Never override `check_throttles`/`get_throttles`.
    # The IP throttles skip authenticated users, so the member throttle closes the
    # signed-in probing path without spending anonymous callers' existing budgets twice.
    throttle_classes = [
        CheckinLookupMemberThrottle,
        CheckinLookupIpBurstThrottle,
        CheckinLookupIpHourThrottle,
    ]
    throttle_scope = "checkin_lookup_ip_burst"

    @extend_schema(
        tags=["Public requests"],
        summary="Find your check-in entry by name",
        request=CheckinLookupRequestSerializer,
        responses={200: CheckinMatchSerializer(many=True), **PUBLIC_ERROR_RESPONSES},
    )
    def post(self, request, makerspace_slug, *args, **kwargs):
        makerspace = get_public_makerspace(makerspace_slug)
        if not checkin_requests_allowed(makerspace):
            # 404 rather than 403: on a makerspace not running this policy the
            # endpoint does not conceptually exist, and saying so would advertise a
            # surface the operator has not enabled.
            return Response(
                {"detail": "Not found.", "code": "not_found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not any_checkin_consumer(makerspace):
            # Fail closed BEFORE the upstream fetch, and with the very body the borrow
            # submit returns with `request_workflow` off: offering a roster match the
            # space can do nothing with only moved the refusal to the last step.
            raise ValidationError({"module": "request_workflow is disabled for this makerspace."})

        serializer = CheckinLookupRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            # Cached: this is a UI affordance, not the authorization decision. Submit
            # refetches without the cache -- see `client.fetch_roster`.
            roster = client.fetch_roster(makerspace, cached=True)
        except CheckinUnavailable as exc:
            return Response(
                {"detail": unavailable_detail(exc), "code": "checkin_unavailable", "reason": unavailable_reason(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        now = timezone.now()
        space_id = makerspace.checkin_space_id
        purpose = checkin_config(makerspace).purpose
        matches = []
        for entry in matching.candidates(roster, serializer.validated_data["name"]):
            reason = refusal_reason(entry, now, space_id=space_id, purpose=purpose)
            if reason == REASON_SPACE:
                # Discarded, not reported. A roster may serve many spaces, so an entry
                # bound to another upstream spaceId belongs to a different makerspace;
                # returning it here would republish that space's mid, display name,
                # avatar, purpose and project name through this tenant's endpoint.
                # docs/INVARIANTS.md: "Entries whose spaceId does not match are discarded."
                continue
            matches.append(
                {
                    "mid": entry.mid,
                    "name": entry.name,
                    "avatar": entry.avatar,
                    "purpose": entry.purpose,
                    "project_name": entry.project_name,
                    "eligible": reason == ELIGIBLE,
                    "reason": reason,
                }
            )
        return Response(CheckinMatchSerializer(matches, many=True).data)

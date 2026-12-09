from django.db import transaction
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.checkin import identity, verification
from apps.checkin.serializers import (
    CheckinHistoryErrorSerializer,
    CheckinHistoryMigrationLockedSerializer,
    CheckinHistoryRequestSerializer,
    CheckinHistoryResponseSerializer,
    CheckinHistoryUnavailableSerializer,
    CheckinHistoryValidationErrorSerializer,
)
from apps.checkin.throttles import (
    CheckinHistoryIpBurstThrottle,
    CheckinHistoryIpHourThrottle,
    CheckinHistoryMemberThrottle,
    CheckinHistoryMidThrottle,
    charge_verified_mid,
)
from apps.checkin.verification import roster_binding
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.recent_by_status import recent_by_status
from apps.makerspaces.guards import require_module
from apps.makerspaces.lookup import get_public_makerspace
from apps.makerspaces.models import Makerspace
from apps.makerspaces.origin_scope import NO_STAFF_ORIGIN_SCOPE, staff_origin_scope
from apps.makerspaces.request_access import checkin_requests_allowed
from apps.makerspaces.servability import servable_queryset
from apps.openapi import PUBLIC_API_AUTH_PARAMETERS

_PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}


class CheckinHistoryView(APIView):
    permission_classes = (AllowAny,)
    # DRF charges these before dispatch. The mid budget requires fresh verification.
    throttle_classes = (
        CheckinHistoryMemberThrottle,
        CheckinHistoryIpBurstThrottle,
        CheckinHistoryIpHourThrottle,
    )
    throttle_scope = CheckinHistoryMemberThrottle.scope

    @extend_schema(
        tags=["Public requests"],
        summary="Read recent hardware requests for a verified check-in",
        auth=[{"jwtAuth": []}, {}],
        parameters=PUBLIC_API_AUTH_PARAMETERS,
        request=CheckinHistoryRequestSerializer,
        responses={
            200: CheckinHistoryResponseSerializer,
            400: OpenApiResponse(
                CheckinHistoryValidationErrorSerializer,
                "Invalid input or module disabled.",
            ),
            401: CheckinHistoryErrorSerializer,
            403: OpenApiResponse(
                CheckinHistoryErrorSerializer, "Check-in or origin scope refused."
            ),
            404: OpenApiResponse(
                CheckinHistoryErrorSerializer,
                "Makerspace or check-in policy unavailable.",
            ),
            423: OpenApiResponse(
                CheckinHistoryMigrationLockedSerializer,
                "Makerspace frozen for tenant migration.",
            ),
            429: CheckinHistoryErrorSerializer,
            503: OpenApiResponse(
                CheckinHistoryUnavailableSerializer,
                "The check-in roster could not be read.",
            ),
        },
    )
    def post(self, request, makerspace_slug, *args, **kwargs):
        makerspace = get_public_makerspace(makerspace_slug)
        if not checkin_requests_allowed(makerspace):
            return Response(
                {"detail": "Not found.", "code": "not_found"},
                status=status.HTTP_404_NOT_FOUND,
                headers=_PRIVATE_HEADERS,
            )
        require_module(makerspace, "request_workflow")
        # Check the origin against the exact tenant used for verification. An
        # ambiguous origin also fails this check.
        scope = staff_origin_scope(request)
        selected = getattr(request, "selected_makerspace_id", None)
        if (scope is not NO_STAFF_ORIGIN_SCOPE and scope != makerspace.pk) or (
            selected is not None and selected != makerspace.pk
        ):
            raise PermissionDenied("Request history is outside this site's makerspace.")

        serializer = CheckinHistoryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        mid = data["checkin_mid"]
        binding = roster_binding(makerspace)
        entry = verification.verify(makerspace, mid=mid, typed_name=data["name"])
        charge_verified_mid(
            request, self, makerspace, mid, throttles=(CheckinHistoryMidThrottle,)
        )

        groups = _recent_groups(makerspace, entry, binding)
        return Response(
            CheckinHistoryResponseSerializer({"groups": groups}).data,
            headers=_PRIVATE_HEADERS,
        )


def _recent_groups(makerspace, entry, binding):
    # Verification performed upstream I/O outside the transaction. Hold the same
    # row lock as the settings writers from the recheck through history selection.
    existing = identity.find_existing(makerspace, entry)
    with transaction.atomic():
        # Verified identity refresh also locks the makerspace before the user.
        current = (
            servable_queryset(Makerspace.objects.select_for_update(no_key=True))
            .filter(pk=makerspace.pk)
            .first()
        )
        if (
            current is None
            or not checkin_requests_allowed(current)
            or not binding
            or roster_binding(current) != binding
        ):
            return []
        require_module(current, "request_workflow")
        verification.require_eligible_entry(current, entry)
        if existing is None:
            return []
        existing.user = User.objects.select_for_update(no_key=True).get(pk=existing.user_id)
        try:
            identity._refuse_unusable(existing, allow_restricted=True)
        except PermissionDenied:
            return []
        requests = HardwareRequest.objects.filter(
            makerspace=current,
            requester_id=existing.user_id,
            requester__is_active=True,
            requester__access_status__in=(User.AccessStatus.ACTIVE, User.AccessStatus.RESTRICTED),
            checkin_identity=existing,
            checkin_roster_binding=binding,
        )
        revised_at = verification.latest_roster_change(current)
        if revised_at is not None:
            requests = requests.filter(checkin_verified_at__gt=revised_at)
        return recent_by_status(requests, per_status=3)

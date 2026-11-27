"""Member self-cancellation of an event registration.

Ownership is the durable `EventRegistration.member` (through `registrations_for_space`),
never the contact email on the row. Ported from upstream `8491a867`; this fork adds the
"before the event starts" rule (checked under the event lock in the service) and the
refund-owed marking of a settled charge (`payments.refunds`).
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.events import services
from apps.events.member_history import registrations_for_space
from apps.events.models import EventRegistration
from apps.events.serializers_admin import EmptyActionSerializer
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.makerspaces.guards import require_module
from apps.makerspaces.member_activity_service import active_membership
from apps.presence.guard import MemberPresenceRequired


class MemberRegistrationCancelResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[EventRegistration.Status.CANCELLED], read_only=True,
    )


class MemberEventRegistrationCancelView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Member events"],
        summary="Cancel the caller's event registration",
        description=(
            "Allowed until the event starts. Frees the seat (promoting the waitlist under "
            "the event's policy), cancels a pending charge, and marks a settled charge "
            "refund-owed for staff to pay back. No gateway refund is issued."
        ),
        request=EmptyActionSerializer,
        responses={
            200: MemberRegistrationCancelResponseSerializer,
            400: OpenApiResponse(
                {"type": "object", "additionalProperties": {}},
                description="Invalid body or events module disabled (field-keyed errors).",
            ),
            401: OpenApiResponse(ErrorSerializer, description="Authentication is required."),
            403: OpenApiResponse(ErrorSerializer, description="An active membership is required."),
            404: OpenApiResponse(ErrorSerializer, description="Owned registration not found."),
            409: OpenApiResponse(
                ErrorSerializer,
                description="Registration is not live, or the event has already started.",
            ),
        },
    )
    def post(self, request, makerspace_id, pk):
        membership = active_membership(request.user, makerspace_id)
        if membership is None:
            raise MemberPresenceRequired()
        space = membership.makerspace
        require_module(space, "events")
        # Fetch through the disabled-host-inclusive read so a host whose events module is
        # off answers 400 below instead of a misleading 404.
        registration = get_object_or_404(
            registrations_for_space(space, request.user, include_disabled_hosts=True)
            .select_related("event__makerspace"),
            pk=pk,
        )
        require_module(registration.event.makerspace, "events")
        EmptyActionSerializer(data=request.data).is_valid(raise_exception=True)
        registration = services.cancel_registration(
            registration, actor=request.user, before_start=True,
        )
        return Response(MemberRegistrationCancelResponseSerializer(registration).data)

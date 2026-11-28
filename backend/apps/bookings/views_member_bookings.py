"""Member self-cancellation of their own booking, mounted under `/api/v1/member/`."""

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.bookings.models import Booking
from apps.bookings.services_member_bookings import member_cancel_booking
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.makerspaces.guards import require_module
from apps.makerspaces.member_activity_service import active_membership
from apps.presence.guard import MemberPresenceRequired


class MemberBookingCancelResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[Booking.Status.CANCELLED], read_only=True)


class MemberBookingCancelView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Member bookings"],
        summary="Cancel the caller's own future booking",
        description=(
            "Pending or confirmed bookings that have not started. A pending charge is "
            "cancelled; a settled charge is marked refund-owed for staff to pay back. "
            "No gateway refund is issued."
        ),
        request=None,
        responses={
            200: MemberBookingCancelResponseSerializer,
            400: OpenApiResponse(
                {"type": "object", "additionalProperties": {}},
                description="Unexpected body or bookings module disabled.",
            ),
            401: OpenApiResponse(ErrorSerializer, description="Authentication is required."),
            403: OpenApiResponse(ErrorSerializer, description="An active membership is required."),
            404: OpenApiResponse(ErrorSerializer, description="Owned booking not found."),
            409: OpenApiResponse(
                ErrorSerializer, description="Booking is not open or has already started.",
            ),
        },
    )
    def post(self, request, makerspace_id, pk):
        membership = active_membership(request.user, makerspace_id)
        if membership is None:
            raise MemberPresenceRequired()
        require_module(membership.makerspace, "bookings")
        if request.data:
            raise ValidationError({field: "Unexpected field." for field in request.data})
        # Ownership is the durable `member` FK, never the contact email on the row.
        booking = get_object_or_404(
            Booking.objects.select_related("space__makerspace"),
            pk=pk, member=request.user, space__makerspace_id=membership.makerspace_id,
        )
        booking = member_cancel_booking(booking, member=request.user)
        return Response(MemberBookingCancelResponseSerializer(booking).data)

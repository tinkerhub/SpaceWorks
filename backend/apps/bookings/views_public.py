from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.apiclients.throttling import BookingSubmissionThrottle, ClientTierRateThrottle
from apps.bookings import services_bookings
from apps.bookings.models import BookableSpace, Booking
from apps.bookings.serializers_public import (
    PublicBookableSpaceSerializer,
    PublicBookingEligibilitySerializer,
    PublicBookingInputSerializer,
    PublicBookingResponseSerializer,
    PublicSpaceAvailabilityQuerySerializer,
    PublicSpaceAvailabilitySerializer,
)
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.makerspaces.guards import require_module
from apps.makerspaces.lookup import get_public_makerspace
from apps.openapi import PUBLIC_API_AUTH_PARAMETERS
from apps.presence.guard import require_active_member_presence


LOOSE_ERROR_SCHEMA = {'type': 'object', 'additionalProperties': {}}

PUBLIC_BOOKING_ERRORS = {
    400: OpenApiResponse(LOOSE_ERROR_SCHEMA, description='Invalid request.'),
    404: OpenApiResponse(LOOSE_ERROR_SCHEMA, description='Space not found.'),
    429: OpenApiResponse(LOOSE_ERROR_SCHEMA, description='Rate limit exceeded.'),
}
PUBLIC_BOOKING_SUBMISSION_ERRORS = {
    **PUBLIC_BOOKING_ERRORS,
    401: OpenApiResponse(ErrorSerializer, description='Authentication is required.'),
    403: OpenApiResponse(ErrorSerializer, description='Active membership and presence are required.'),
    409: OpenApiResponse(ErrorSerializer, description='Booking conflict.'),
}


def _public_spaces(makerspace):
    return BookableSpace.objects.filter(
        makerspace=makerspace,
        is_public=True,
        is_active=True,
    )


def _admit_public_booking(user, makerspace_slug, public_token):
    makerspace = get_public_makerspace(makerspace_slug)
    require_module(makerspace, "bookings")
    space = get_object_or_404(_public_spaces(makerspace), public_token=public_token)
    require_active_member_presence(user, makerspace)
    return space


class PublicBookingEligibilityView(APIView):
    permission_classes = [IsAuthenticated]
    # ClientTierRateThrottle shares the same bucket across all endpoints for a
    # signed client. Use the dedicated read scope even for signed browser traffic.
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_read"

    @extend_schema(
        tags=["Public bookings"], summary="Check eligibility to submit a public booking",
        request=None, parameters=PUBLIC_API_AUTH_PARAMETERS,
        responses={200: PublicBookingEligibilitySerializer, **PUBLIC_BOOKING_SUBMISSION_ERRORS},
    )
    def get(self, request, makerspace_slug, public_token):
        _admit_public_booking(request.user, makerspace_slug, public_token)
        return Response({"eligible": True}, headers={"Cache-Control": "private, no-store"})


class PublicBookableSpaceListView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = 'public_read'

    @extend_schema(
        tags=['Public bookings'],
        auth=[],
        request=None,
        responses={
            200: PublicBookableSpaceSerializer(many=True),
            **PUBLIC_BOOKING_ERRORS,
        },
    )
    def get(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        require_module(makerspace, 'bookings')
        spaces = _public_spaces(makerspace).order_by('name', 'id')
        return Response(PublicBookableSpaceSerializer(spaces, many=True).data)


class PublicSpaceAvailabilityView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = 'public_read'

    @extend_schema(
        tags=['Public bookings'],
        auth=[],
        request=None,
        parameters=[PublicSpaceAvailabilityQuerySerializer],
        responses={
            200: PublicSpaceAvailabilitySerializer,
            **PUBLIC_BOOKING_ERRORS,
        },
    )
    def get(self, request, makerspace_slug, public_token):
        makerspace = get_public_makerspace(makerspace_slug)
        require_module(makerspace, 'bookings')
        space = get_object_or_404(
            _public_spaces(makerspace),
            public_token=public_token,
        )
        query = PublicSpaceAvailabilityQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        starts_at = query.validated_data['starts_at']
        ends_at = query.validated_data['ends_at']

        availability = None
        if space.show_public_availability:
            bookings = Booking.objects.filter(
                space=space,
                status=Booking.Status.CONFIRMED,
                starts_at__lt=ends_at,
                ends_at__gt=starts_at,
            ).only('starts_at', 'ends_at', 'name').order_by('starts_at', 'id')
            availability = [
                {
                    'starts_at': booking.starts_at,
                    'ends_at': booking.ends_at,
                    'booker_name': (
                        booking.name if space.show_public_booker_names else None
                    ),
                }
                for booking in bookings
            ]

        payload = {
            'public_token': space.public_token,
            'starts_at': starts_at,
            'ends_at': ends_at,
            'availability': availability,
        }
        return Response(PublicSpaceAvailabilitySerializer(payload).data)


class PublicBookingSubmissionView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [BookingSubmissionThrottle]
    throttle_scope = 'booking_submit'

    @extend_schema(
        tags=['Public bookings'],
        parameters=[OpenApiParameter("eligibility", bool, description="Check eligibility only. Send an empty body.")],
        request=PublicBookingInputSerializer,
        responses={
            200: OpenApiResponse({"type": "object", "properties": {"eligible": {"type": "boolean"}}}),
            201: PublicBookingResponseSerializer,
            **PUBLIC_BOOKING_SUBMISSION_ERRORS,
        },
    )
    def post(self, request, makerspace_slug, public_token):
        space = _admit_public_booking(request.user, makerspace_slug, public_token)

        if request.query_params.get("eligibility") == "true":
            return Response({"eligible": True}, headers={"Cache-Control": "no-store"})

        website = request.data.get('website')
        if website and str(website).strip():
            expected_status = (
                Booking.Status.CONFIRMED
                if space.approval_mode == BookableSpace.ApprovalMode.INSTANT
                else Booking.Status.PENDING
            )
            return Response(
                {'status': expected_status},
                status=status.HTTP_201_CREATED,
            )

        serializer = PublicBookingInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking = services_bookings.create_booking(
            space,
            member=request.user,
            actor=request.user,
            public_submission=True,
            **serializer.validated_data,
        )
        return Response(
            PublicBookingResponseSerializer(booking).data,
            status=status.HTTP_201_CREATED,
        )

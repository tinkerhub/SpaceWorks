"""Private hardware-request history using the public status field allowlist."""

from typing import ClassVar

from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    PolymorphicProxySerializer,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.request_history import (
    RequestHistoryErrorSerializer,
    RequestHistoryModuleErrorSerializer,
    RequestHistoryPagination,
    require_history_account,
)
from apps.hardware_requests.models import HardwareRequest
from apps.hardware_requests.recent_by_status import recent_by_status
from apps.hardware_requests.serializers_public import PublicRequestStatusSerializer
from apps.makerspaces.guards import require_module
from apps.makerspaces.lookup import get_public_makerspace
from apps.openapi import PUBLIC_API_AUTH_PARAMETERS


class OwnRequestStatusSerializer(PublicRequestStatusSerializer):
    public_token = serializers.UUIDField(read_only=True)


class OwnRecentRequestGroupSerializer(serializers.Serializer):
    status = serializers.CharField(read_only=True)
    count = serializers.IntegerField(read_only=True)
    results = OwnRequestStatusSerializer(many=True, read_only=True)


class OwnRecentRequestsSerializer(serializers.Serializer):
    groups = OwnRecentRequestGroupSerializer(many=True, read_only=True)


@extend_schema(
    tags=["Public requests"],
    summary="List my hardware requests in this makerspace",
    description=(
        "Requires an active personal account; a restricted member's return-only session "
        "may also read it. Returns only requests owned by the signed-in account, "
        "regardless of community membership or current check-in. With no view "
        "parameter, returns pages of 24 requests, newest first. With view=recent, "
        "returns up to three requests per non-draft status, newest first within each "
        "group, with the total count for that status. The recent view ignores page."
    ),
    auth=[{"jwtAuth": []}],
    parameters=[
        *PUBLIC_API_AUTH_PARAMETERS,
        OpenApiParameter(
            "view",
            str,
            OpenApiParameter.QUERY,
            enum=["recent"],
            description="Omit for paginated history or set to recent for grouped history.",
        ),
        OpenApiParameter(
            "Cache-Control",
            str,
            OpenApiParameter.HEADER,
            response=[200],
            description="The recent view sends private, no-store.",
        ),
    ],
    responses={
        200: PolymorphicProxySerializer(
            component_name="OwnRequestsResponse",
            serializers=[
                inline_serializer(
                    name="PaginatedOwnRequestStatusList",
                    fields={
                        "count": serializers.IntegerField(),
                        "next": serializers.URLField(allow_null=True, required=False),
                        "previous": serializers.URLField(
                            allow_null=True, required=False
                        ),
                        "results": OwnRequestStatusSerializer(many=True),
                    },
                ),
                OwnRecentRequestsSerializer,
            ],
            resource_type_field_name=None,
            many=False,
        ),
        400: OpenApiResponse(
            PolymorphicProxySerializer(
                component_name="OwnRequestsBadRequest",
                serializers=[
                    RequestHistoryModuleErrorSerializer,
                    inline_serializer(
                        name="OwnRequestsViewError",
                        fields={
                            "view": serializers.ListField(child=serializers.CharField())
                        },
                    ),
                ],
                resource_type_field_name=None,
            ),
            description="Request workflow module disabled or invalid view parameter.",
        ),
        401: OpenApiResponse(
            RequestHistoryErrorSerializer, description="Authentication required."
        ),
        403: OpenApiResponse(
            RequestHistoryErrorSerializer, description="Account or site scope refused."
        ),
        404: OpenApiResponse(
            RequestHistoryErrorSerializer, description="Makerspace or page not found."
        ),
    },
)
class OwnRequestsView(ListAPIView):
    permission_classes: ClassVar = [IsAuthenticated]
    serializer_class = OwnRequestStatusSerializer
    pagination_class = RequestHistoryPagination

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return HardwareRequest.objects.none()
        return (
            self._owned_requests()
            .prefetch_related("items__product")
            .order_by("-created_at", "-id")
        )

    def _owned_requests(self):
        makerspace = get_public_makerspace(self.kwargs["makerspace_slug"])
        require_history_account(self.request, self, makerspace, allow_restricted=True)
        require_module(makerspace, "request_workflow")
        return HardwareRequest.objects.filter(
            makerspace=makerspace,
            requester=self.request.user,
        )

    def list(self, request, *args, **kwargs):
        if "view" not in request.query_params:
            return super().list(request, *args, **kwargs)

        queryset = self._owned_requests()
        if request.query_params.getlist("view") != ["recent"]:
            raise serializers.ValidationError({"view": ["Expected 'recent'."]})

        groups = recent_by_status(self.filter_queryset(queryset), with_counts=True)
        serializer = OwnRecentRequestsSerializer(
            {"groups": groups}, context=self.get_serializer_context()
        )
        return Response(serializer.data, headers={"Cache-Control": "private, no-store"})

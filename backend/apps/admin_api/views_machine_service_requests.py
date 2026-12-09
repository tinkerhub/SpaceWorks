"""Staff list, detail, and intake views for machine-service requests."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.accounts.models import User
from apps.admin_api.permissions import IsActiveStaff
from apps.admin_api.serializers_machine_service import (
    MachineServiceRequestSerializer,
    MachineServiceSubmitSerializer,
)
from apps.admin_api.views_machine_service_common import (
    SERVICE_ERRORS,
    SERVICE_FILTERS,
    _query_int,
    _read_or_collect_queryset,
    _readable_or_collectable_request,
    _response,
    _serializer_context,
    _visible_makerspace,
)
from apps.machines import role_scope, service_workflow
from apps.machines.models import Machine
from apps.machines.service_idempotency import ServiceRetry
from apps.makerspaces.models import MakerspaceMembership


class MachineServiceRequestListCreateView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin machine service"],
        summary="List machine service requests",
        parameters=SERVICE_FILTERS,
        responses={200: MachineServiceRequestSerializer(many=True), **SERVICE_ERRORS},
    )
    def get(self, request, makerspace_id, *args, **kwargs):
        makerspace = _visible_makerspace(
            request.user, makerspace_id, rbac.Action.COLLECT_SERVICE_REQUEST
        )
        rows = _read_or_collect_queryset(request.user, makerspace.pk)
        status_value = request.query_params.get("status")
        if status_value not in (None, ""):
            rows = rows.filter(status=status_value)
        for name, field in (
            ("machine", "bucket__machine_id"),
            ("bucket", "bucket_id"),
            ("queue", "queue_id"),
        ):
            if value := _query_int(request, name):
                rows = rows.filter(**{field: value})
        # The id is preferred: slugs are unique only within the global/tenant split.
        if machine_type_id := _query_int(request, "machine_type_id"):
            rows = rows.filter(
                Q(queue__machine_type_id=machine_type_id)
                | Q(bucket__machine__machine_type_id=machine_type_id)
            )
        elif machine_type := request.query_params.get("machine_type"):
            rows = rows.filter(
                Q(queue__machine_type__slug=machine_type)
                | Q(bucket__machine__machine_type__slug=machine_type)
            )
        rows = list(rows.order_by("-created_at"))
        return Response(
            MachineServiceRequestSerializer(
                rows,
                many=True,
                context=_serializer_context(request.user, makerspace, rows),
            ).data
        )

    @extend_schema(
        tags=["Admin machine service"],
        summary="Submit a machine service request for a member",
        request=MachineServiceSubmitSerializer,
        responses={201: MachineServiceRequestSerializer, **SERVICE_ERRORS},
    )
    def post(self, request, makerspace_id, *args, **kwargs):
        makerspace = _visible_makerspace(request.user, makerspace_id)
        serializer = MachineServiceSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        member = get_object_or_404(
            MakerspaceMembership.objects.select_related("user").filter(
                makerspace=makerspace,
                status="active",
                user_id=data["requester_id"],
                user__is_active=True,
                user__access_status=User.AccessStatus.ACTIVE,
            )
        )

        def scoped_machines():
            return Machine.objects.filter(
                role_scope.scoped_q(request.user, [makerspace.pk]), makerspace=makerspace,
            )

        machine = get_object_or_404(
            scoped_machines(),
            pk=data["machine_id"],
        )

        def authorize(target):
            get_object_or_404(scoped_machines(), pk=target.pk)

        requester = member.user
        row = service_workflow.submit(
            machine,
            requester,
            actor=request.user,
            member=requester,
            requester_name=(
                data.get("requester_name")
                or requester.get_full_name().strip()
                or requester.username
            ),
            contact_email=data.get("contact_email") or requester.email,
            contact_phone=data.get("contact_phone") or requester.phone,
            title=data["title"],
            description=data.get("description", ""),
            source_link=data.get("source_link", ""),
            capability_payload=data.get("capability_payload"),
            retry=ServiceRetry.from_input(makerspace.pk, request.user, "staff-submit", data),
            authorize=authorize,
        )
        return _response(row, request.user, status.HTTP_201_CREATED)


class MachineServiceRequestDetailView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin machine service"],
        summary="Retrieve a machine service request",
        responses={200: MachineServiceRequestSerializer, **SERVICE_ERRORS},
    )
    def get(self, request, pk, *args, **kwargs):
        return _response(_readable_or_collectable_request(request.user, pk), request.user)

from django.db.models import Exists, OuterRef
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers
from rest_framework.pagination import PageNumberPagination

from apps.accounts import rbac
from apps.admin_api.permissions import staff_list_makerspace_filter
from apps.boxes.access import makerspace_for_action
from apps.boxes.api_views_qr import QR_ORIGIN_ERRORS, CreateBoxQrView
from apps.boxes.models import Box, QrCode
from apps.hardware_requests.box_holding import with_box_holder
from apps.hardware_requests.handover_boxes import active_public_container_loans
from apps.makerspaces.guards import require_module


class AssignmentContainerSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    label = serializers.CharField(read_only=True)
    has_active_tool_loan = serializers.BooleanField(required=False)
    held_by_request_id = serializers.IntegerField(
        read_only=True, allow_null=True, source="_held_by_request_id",
    )


class AssignmentContainerPagination(PageNumberPagination):
    page_size_query_param = "page_size"
    max_page_size = 1000


class ContainerQrView(CreateBoxQrView, generics.ListAPIView):
    serializer_class = AssignmentContainerSerializer
    pagination_class = AssignmentContainerPagination

    def get_queryset(self):
        makerspace_id = staff_list_makerspace_filter(self.request)
        if makerspace_id is None:
            raise serializers.ValidationError({"makerspace_id": "Select a makerspace."})
        makerspace = makerspace_for_action(self.request.user, rbac.Action.ASSIGN_BOX, makerspace_id)
        require_module(makerspace, "containers")
        require_module(makerspace, "request_workflow")
        labels = QrCode.objects.filter(payload=OuterRef("code"))
        usable_labels = labels.filter(
            makerspace=makerspace, target_type=QrCode.TargetType.BOX, target_id=OuterRef("pk"),
            status=QrCode.Status.ACTIVE,
        )
        boxes = Box.objects.filter(makerspace=makerspace, is_active=True).filter(
            ~Exists(labels) | Exists(usable_labels),
        )
        query = serializers.CharField(max_length=64, allow_blank=False)
        if "payload" in self.request.query_params:
            payload = query.run_validation(self.request.query_params["payload"])
            boxes = boxes.filter(code=payload)
        active_loans = active_public_container_loans(OuterRef("pk"), makerspace)
        return with_box_holder(boxes).annotate(has_active_tool_loan=Exists(active_loans)).order_by("label", "pk")

    @extend_schema(
        tags=["QR assets"], summary="List or resolve active containers for request assignment",
        parameters=[
            OpenApiParameter("makerspace_id", int, required=True),
            OpenApiParameter("payload", str, description="Resolve this exact container label without recording a scan."),
        ],
        responses={200: AssignmentContainerSerializer(many=True), **QR_ORIGIN_ERRORS},
    )
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

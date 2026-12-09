from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import generics, serializers
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff, require_action, staff_list_makerspace_filter
from apps.admin_api.serializers_inventory import InventoryProductAdminSerializer
from apps.admin_api.views_inventory import InventoryPagination
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.inventory import availability
from apps.inventory.models import InventoryProduct
from apps.makerspaces.guards import require_module


@extend_schema(parameters=[
    OpenApiParameter("makerspace", int, OpenApiParameter.QUERY),
    OpenApiParameter("makerspace_id", int, OpenApiParameter.QUERY),
])
class NeedsFixShelfListView(generics.ListAPIView):
    """The to-be-fixed shelf: products that currently have units awaiting repair."""

    serializer_class = InventoryProductAdminSerializer
    permission_classes = [IsActiveStaff]
    pagination_class = InventoryPagination

    def get_queryset(self):
        qs = rbac.scope_by_action(
            self.request.user,
            rbac.Action.VIEW_INVENTORY,
            InventoryProduct.objects.select_related("makerspace", "box", "category"),
        ).filter(needs_fix_quantity__gt=0)
        makerspace_id = staff_list_makerspace_filter(self.request)
        if makerspace_id:
            qs = qs.filter(makerspace_id=makerspace_id)
        else:
            qs = rbac.hide_from_superadmin(self.request.user, qs, "makerspace_id")
        return qs.order_by("name")


class NeedsFixActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["repair", "scrap", "shelve"])
    quantity = serializers.IntegerField(min_value=1)
    expected_needs_fix = serializers.IntegerField(min_value=0, required=False)
    expected_available = serializers.IntegerField(min_value=0, required=False)

    def validate(self, attrs):
        for field, other in (
            ("expected_needs_fix", "expected_available"),
            ("expected_available", "expected_needs_fix"),
        ):
            if field not in attrs and other in attrs:
                raise serializers.ValidationError({field: "Supply both expected counts together."})
        return attrs


class NeedsFixActionView(APIView):
    """Move units onto the shelf, back to available, or out of inventory."""

    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Move inventory units to, from, or out of the to-be-fixed shelf",
        description="Expected counts are optional. Supply both to require the displayed counts to match.",
        request=NeedsFixActionSerializer,
        responses={
            200: InventoryProductAdminSerializer,
            400: OpenApiResponse(description="Invalid action, counts, or quantity-tracked stock."),
            403: OpenApiResponse(description="Edit inventory permission required."),
            404: OpenApiResponse(description="Product outside accessible inventory."),
            409: OpenApiResponse(
                ErrorSerializer,
                description="stale_count: a displayed quantity changed before the move.",
            ),
        },
    )
    def post(self, request, pk, *args, **kwargs):
        product = get_object_or_404(
            rbac.scope_by_action(
                request.user,
                rbac.Action.VIEW_INVENTORY,
                InventoryProduct.objects.select_related("makerspace"),
            ),
            pk=pk,
        )
        require_module(product.makerspace_id, "staff_admin")
        require_action(request.user, rbac.Action.EDIT_INVENTORY, product.makerspace_id)
        serializer = NeedsFixActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        move = {
            "repair": availability.repair_from_needs_fix,
            "shelve": availability.move_available_to_needs_fix,
            "scrap": availability.scrap_from_needs_fix,
        }[data["action"]]
        try:
            with transaction.atomic():
                locked = move(
                    product, data["quantity"], actor=request.user,
                    expected_needs_fix=data.get("expected_needs_fix"),
                    expected_available=data.get("expected_available"),
                )
        except availability.InsufficientStock as exc:
            raise ValidationError(str(exc)) from exc
        return Response(InventoryProductAdminSerializer(locked).data)

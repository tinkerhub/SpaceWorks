from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView


class InventoryPagination(PageNumberPagination):
    # Opt-in larger pages (?page_size=) so pickers that need the full product list
    # (e.g. direct handout / transfers) aren't limited to the default first 24.
    page_size_query_param = "page_size"
    max_page_size = 1000

from apps.accounts import rbac
from apps.admin_api.inventory_filters import apply_inventory_list_filters
from apps.admin_api.permissions import IsActiveStaff, require_action
from apps.admin_api.serializers_inventory import (
    InventoryProductAdminCreateSerializer,
    InventoryProductAdminSerializer,
    InventoryProductAdminUpdateSerializer,
    InventoryQuantityAdjustmentSerializer,
)
from apps.audit import services as audit
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.inventory import availability
from apps.inventory.models import InventoryProduct
from apps.makerspaces.guards import require_module


@extend_schema(tags=["Admin inventory"], summary="List or create inventory products")
@extend_schema_view(post=extend_schema(
    description="Quantity products start with every unit available: total_quantity and available_quantity must match (send either one and the other is set equal). Individual products must start with zero stock and need the asset_units module; generate verified units in QR Tools afterwards.",
    responses={201: InventoryProductAdminSerializer, 400: OpenApiResponse(description="Invalid product, total and available that differ, nonzero individual initial stock, individual tracking without the asset_units module, or protected quantity buckets supplied.")},
))
class InventoryListCreateView(generics.ListCreateAPIView):
    serializer_class = InventoryProductAdminSerializer
    permission_classes = [IsActiveStaff]
    pagination_class = InventoryPagination

    def get_serializer_class(self):
        if self.request.method == "POST":
            return InventoryProductAdminCreateSerializer
        return InventoryProductAdminSerializer

    def get_queryset(self):
        makerspace_id = self.kwargs["makerspace_id"]
        require_module(makerspace_id, "staff_admin")
        require_action(self.request.user, rbac.Action.VIEW_INVENTORY, makerspace_id)
        qs = (
            InventoryProduct.objects.filter(makerspace_id=makerspace_id)
            .select_related("category", "makerspace")
            .order_by("name")
        )
        return apply_inventory_list_filters(qs, self.request.query_params)

    def perform_create(self, serializer):
        makerspace_id = self.kwargs["makerspace_id"]
        require_module(makerspace_id, "staff_admin")
        require_action(self.request.user, rbac.Action.EDIT_INVENTORY, makerspace_id)
        _assert_box_in_makerspace(serializer.validated_data.get("box"), makerspace_id)
        _assert_category_in_makerspace(
            serializer.validated_data.get("category"), makerspace_id
        )
        instance = serializer.save(makerspace_id=makerspace_id)
        audit.record(
            self.request.user,
            "inventory.created",
            makerspace=instance.makerspace,
            target=instance,
        )


@extend_schema(tags=["Admin inventory"], summary="Retrieve or update inventory product")
@extend_schema_view(
    patch=extend_schema(
        responses={
            200: InventoryProductAdminSerializer,
            400: OpenApiResponse(description="Invalid field, a quantity bucket was sent, the staff_admin module is disabled, switching to individual tracking while the asset_units module is disabled, or unarchiving would exceed the managed product or asset limit (limit_reached)."),
            409: OpenApiResponse(
                ErrorSerializer,
                description="tracking_mode_locked: the tracking mode cannot change while the "
                "product holds stock, has unit assets or is on an open request; use the "
                "convert-to-units / convert-to-quantity actions for stocked items.",
            ),
        }
    )
)
class InventoryDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = InventoryProductAdminSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "patch", "head", "options"]

    def get_serializer_class(self):
        if self.request.method == "PATCH":
            return InventoryProductAdminUpdateSerializer
        return InventoryProductAdminSerializer

    def get_queryset(self):
        action = (
            rbac.Action.EDIT_INVENTORY
            if self.request.method == "PATCH"
            else rbac.Action.VIEW_INVENTORY
        )
        return rbac.scope_by_action(self.request.user, action, InventoryProduct.objects.select_related("makerspace", "box", "category"))

    def get_object(self):
        product = super().get_object()
        if self.request.method == "PATCH":
            # Same gate as create and the adjust/convert actions; checked before validation.
            require_module(product.makerspace_id, "staff_admin")
        return product

    def perform_update(self, serializer):
        _assert_box_in_makerspace(
            serializer.validated_data.get("box"), serializer.instance.makerspace_id
        )
        _assert_category_in_makerspace(
            serializer.validated_data.get("category"), serializer.instance.makerspace_id
        )
        instance = serializer.save()
        audit.record(
            self.request.user,
            "inventory.updated",
            makerspace=instance.makerspace,
            target=instance,
        )


class InventoryQuantityAdjustmentView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Adjust inventory quantity buckets",
        request=InventoryQuantityAdjustmentSerializer,
        responses={
            200: InventoryProductAdminSerializer,
            400: OpenApiResponse(description="Invalid adjustment (a delta outside +/-1,000,000), insufficient stock, or individual item: use QR Tools and unit-status workflows instead."),
            409: OpenApiResponse(ErrorSerializer, description="stale_count: an expected_* count no longer matches the item (stale screen or repeated submit); nothing changed."),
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
        serializer = InventoryQuantityAdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        expected = {
            f"{bucket}_quantity": data[f"expected_{bucket}"]
            for bucket in ("available", "damaged", "lost")
            if f"expected_{bucket}" in data
        }
        try:
            locked = availability.adjust_manual_quantities(
                product,
                expected=expected,
                delta_available=data["delta_available"],
                delta_damaged=data["delta_damaged"],
                delta_lost=data["delta_lost"],
                reason=data["reason"],
                actor=request.user,
            )
        except availability.InsufficientStock as exc:
            raise ValidationError(str(exc)) from exc
        return Response(InventoryProductAdminSerializer(locked).data)


def _assert_box_in_makerspace(box, makerspace_id):
    """A product may only point at a box in its own makerspace (tenant isolation)."""
    if box is not None and box.makerspace_id != makerspace_id:
        raise ValidationError({"box": "Box belongs to a different makerspace."})


def _assert_category_in_makerspace(category, makerspace_id):
    """A product may only point at a category in its own makerspace."""
    if category is not None and category.makerspace_id != makerspace_id:
        raise ValidationError(
            {"category": "Category belongs to a different makerspace."}
        )

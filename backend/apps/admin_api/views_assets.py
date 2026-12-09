from django.db import transaction
from django.db.models import Case, Value, When
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff, require_action
from apps.admin_api.serializers_inventory import (
    InventoryAssetAdminSerializer,
    InventoryAssetAdminUpdateSerializer,
    InventoryAssetStatusActionSerializer,
)
from apps.admin_api.views_inventory import InventoryPagination
from apps.audit import services as audit
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.makerspaces.guards import require_module, require_module_locked


def _validate_asset_fix_action(asset, action):
    if asset.product.tracking_mode != TrackingMode.INDIVIDUAL:
        raise ValidationError("Asset fix actions are only for individual-tracked products.")
    if action == "shelve" and asset.status not in {
        InventoryAsset.Status.AVAILABLE,
        InventoryAsset.Status.DAMAGED,
    }:
        raise ValidationError("Only available or damaged assets can be moved to the fix shelf.")
    if action == "repair" and asset.status != InventoryAsset.Status.MAINTENANCE:
        raise ValidationError("Only assets on the fix shelf can be moved back to inventory.")


class InventoryAssetListView(generics.ListAPIView):
    serializer_class = InventoryAssetAdminSerializer
    permission_classes = [IsActiveStaff]
    pagination_class = InventoryPagination

    @extend_schema(
        tags=["Admin inventory"],
        summary="List individual assets for an inventory product",
        responses=InventoryAssetAdminSerializer(many=True),
    )
    def get(self, request, product_pk, *args, **kwargs):
        return super().get(request, product_pk, *args, **kwargs)

    def get_queryset(self):
        product = get_object_or_404(
            rbac.scope_by_action(
                self.request.user,
                rbac.Action.VIEW_INVENTORY,
                InventoryProduct.objects.all(),
            ),
            pk=self.kwargs["product_pk"],
        )
        require_module(product.makerspace_id, "staff_admin")
        require_module(product.makerspace_id, "asset_units")
        return (
            InventoryAsset.objects.select_related("product", "box", "makerspace")
            .filter(product=product)
            .order_by(Case(When(status=InventoryAsset.Status.RETIRED, then=Value(1)), default=Value(0)), "asset_tag", "id")
        )


class InventoryAssetDetailView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Update an individual asset",
        request=InventoryAssetAdminUpdateSerializer,
        responses={
            200: InventoryAssetAdminSerializer,
            400: OpenApiResponse(description="Invalid asset edit, ineligible asset, or disabled module."),
            403: OpenApiResponse(description="Active staff access and edit inventory permission required."),
            404: OpenApiResponse(description="Asset not found in the accessible inventory scope."),
        },
    )
    def patch(self, request, pk, *args, **kwargs):
        asset = get_object_or_404(
            rbac.scope_by_action(
                request.user,
                rbac.Action.VIEW_INVENTORY,
                InventoryAsset.objects.select_related("product", "makerspace", "box"),
            ),
            pk=pk,
        )
        require_module(asset.makerspace_id, "staff_admin")
        require_module(asset.makerspace_id, "asset_units")
        require_action(request.user, rbac.Action.EDIT_INVENTORY, asset.makerspace_id)
        with transaction.atomic():
            # Allow an issue's audit FK checks while waiting for its asset lock.
            require_module_locked(asset.makerspace_id, "asset_units", no_key=True)
            locked_asset = availability.lock_asset_for_inventory_edit(asset, request.user)
            # Re-check under the row lock: the asset may have been issued/reserved
            # (or otherwise changed) between the initial read and acquiring the lock.
            if locked_asset.product.tracking_mode != TrackingMode.INDIVIDUAL:
                raise ValidationError("Asset edits are only for individual-tracked products.")
            if locked_asset.status in {
                InventoryAsset.Status.ISSUED,
                InventoryAsset.Status.RESERVED,
            }:
                raise ValidationError("Cannot edit an asset that is currently issued or reserved.")
            serializer = InventoryAssetAdminUpdateSerializer(
                locked_asset, data=request.data, partial=True,
            )
            serializer.is_valid(raise_exception=True)
            fields = sorted(
                field for field, value in serializer.validated_data.items()
                if getattr(locked_asset, field) != value
            )
            before = _asset_edit_snapshot(locked_asset)
            saved = serializer.save() if fields else locked_asset
            if fields:
                audit.record(
                    request.user,
                    "inventory.asset_updated",
                    makerspace=saved.makerspace,
                    target=saved,
                    meta={
                        "product_id": saved.product_id,
                        "fields": fields,
                        "before": before,
                        "after": _asset_edit_snapshot(saved),
                    },
                )
            data = InventoryAssetAdminSerializer(saved).data
        return Response(data)


def _asset_edit_snapshot(asset):
    return {
        "box_id": asset.box_id,
        "public_self_checkout_enabled": asset.public_self_checkout_enabled,
    }


class InventoryAssetStatusActionView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Move a specific individual asset to or from the fix shelf",
        request=InventoryAssetStatusActionSerializer,
        responses={
            200: InventoryAssetAdminSerializer,
            400: OpenApiResponse(
                description="Invalid action, ineligible asset, insufficient stock, or disabled module."
            ),
            403: OpenApiResponse(description="Active staff access and edit inventory permission required."),
            404: OpenApiResponse(description="Asset not found in the accessible inventory scope."),
        },
    )
    def post(self, request, pk, *args, **kwargs):
        asset = get_object_or_404(
            rbac.scope_by_action(
                request.user,
                rbac.Action.VIEW_INVENTORY,
                InventoryAsset.objects.select_related("product", "makerspace", "box"),
            ),
            pk=pk,
        )
        require_module(asset.makerspace_id, "staff_admin")
        require_module(asset.makerspace_id, "asset_units")
        require_action(request.user, rbac.Action.EDIT_INVENTORY, asset.makerspace_id)
        serializer = InventoryAssetStatusActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        action = serializer.validated_data["action"]
        target_status = (
            InventoryAsset.Status.MAINTENANCE
            if action == "shelve"
            else InventoryAsset.Status.AVAILABLE
        )

        try:
            with transaction.atomic():
                # Keep joined product/makerspace reads from taking stronger locks.
                require_module_locked(asset.makerspace_id, "asset_units", no_key=True)
                locked_asset = availability.lock_asset_for_inventory_edit(asset, request.user)
                _validate_asset_fix_action(locked_asset, action)
                updated = availability.move_asset_status(
                    locked_asset, target_status, actor=request.user,
                    audit_action=f"inventory.asset_needs_fix_{action}",
                )
                data = InventoryAssetAdminSerializer(updated).data
        except availability.InsufficientStock as exc:
            raise ValidationError(str(exc)) from exc
        return Response(data)

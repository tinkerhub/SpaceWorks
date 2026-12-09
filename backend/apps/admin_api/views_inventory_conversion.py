"""Stocked tracking-mode conversion and single-unit retirement.

All three are EDIT_INVENTORY decisions on an item that already holds stock, and all
three need the `asset_units` module (they create, fold or retire unit rows). Modules
and authority are re-checked under the makerspace row lock, ahead of the
QR/asset/product locks the services take.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.accounts.models import User
from apps.admin_api.permissions import IsActiveStaff, active_user, require_action
from apps.admin_api.serializers_inventory import (
    InventoryAssetAdminSerializer,
    InventoryProductAdminSerializer,
)
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.inventory import availability
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.makerspaces.guards import require_module, require_module_locked


class AssetRetireRefused(APIException):
    status_code = 409
    default_detail = "This unit cannot be retired right now."
    default_code = "asset_retire_refused"


_COMMON = {
    400: OpenApiResponse(description="The asset_units or staff_admin module is disabled, or the assets quota is reached."),
    403: OpenApiResponse(description="Active staff access and edit inventory permission required."),
    404: OpenApiResponse(description="Not found in the accessible inventory scope."),
}


def _editable_product(request, pk):
    product = get_object_or_404(
        rbac.scope_by_action(
            request.user,
            rbac.Action.VIEW_INVENTORY,
            InventoryProduct.objects.select_related("makerspace"),
        ),
        pk=pk,
    )
    require_module(product.makerspace_id, "staff_admin")
    require_module(product.makerspace_id, "asset_units")
    require_action(request.user, rbac.Action.EDIT_INVENTORY, product.makerspace_id)
    return product


def _lock_inventory_edit(request, target):
    # NO KEY allows a concurrent handover to finish its audit FK checks while we wait.
    space = require_module_locked(target.makerspace_id, "asset_units", no_key=True)
    require_module(space, "staff_admin")
    actor = User.objects.filter(pk=request.user.pk).first()
    if not active_user(actor):
        raise PermissionDenied()
    allowed = rbac.scope_by_action(
        actor, rbac.Action.VIEW_INVENTORY, type(target).objects.filter(makerspace_id=space.pk),
    )
    get_object_or_404(allowed.only("id"), pk=target.pk)
    require_action(actor, rbac.Action.EDIT_INVENTORY, space.pk)


class InventoryConvertToUnitsView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Convert a quantity item to individual unit tracking",
        description=(
            "Creates one unit record per counted unit (available, damaged, lost and fix-shelf "
            "units keep their status) and switches the item to individual tracking; the total "
            "is unchanged. Units are created without QR codes: generate them in QR Tools "
            "(\"Generate missing/new unit QRs\" labels units that have none first)."
        ),
        request=None,
        responses={
            200: InventoryProductAdminSerializer,
            **_COMMON,
            409: OpenApiResponse(
                ErrorSerializer,
                description="tracking_mode_locked: already individual, units reserved or issued, "
                "an open request holds the item, a problem report on it awaits triage, leftover "
                "unit records, counts that do not add up, or more units than one conversion may "
                "create.",
            ),
        },
    )
    def post(self, request, pk, *args, **kwargs):
        product = _editable_product(request, pk)
        with transaction.atomic():
            _lock_inventory_edit(request, product)
            locked = availability.convert_to_individual(product, request.user)
        return Response(InventoryProductAdminSerializer(locked).data)


class InventoryConvertToQuantityView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Convert an individual item back to quantity tracking",
        description=(
            "Keeps the counts derived from the units, switches the item to quantity tracking, "
            "marks every unit record retired and revokes each unit's active QR code."
        ),
        request=None,
        responses={
            200: InventoryProductAdminSerializer,
            **_COMMON,
            409: OpenApiResponse(
                ErrorSerializer,
                description="tracking_mode_locked: already quantity-tracked, a unit is reserved, "
                "issued or on an open loan, an open request holds the item, or a problem report "
                "on it awaits triage.",
            ),
        },
    )
    def post(self, request, pk, *args, **kwargs):
        product = _editable_product(request, pk)
        with transaction.atomic():
            _lock_inventory_edit(request, product)
            locked = availability.convert_to_quantity(product, request.user)
        return Response(InventoryProductAdminSerializer(locked).data)


class InventoryAssetRetireView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Retire one individual unit",
        description=(
            "Takes the unit out of inventory for good: its status becomes retired, its active "
            "QR code is revoked and the item's total drops by one."
        ),
        request=None,
        responses={
            200: InventoryAssetAdminSerializer,
            **_COMMON,
            409: OpenApiResponse(
                description="asset_retire_refused: already retired, reserved, issued, on an "
                "open loan, or the last available unit held for an accepted request.",
            ),
        },
    )
    def post(self, request, pk, *args, **kwargs):
        asset = get_object_or_404(
            rbac.scope_by_action(
                request.user,
                rbac.Action.VIEW_INVENTORY,
                InventoryAsset.objects.select_related("makerspace"),
            ),
            pk=pk,
        )
        require_module(asset.makerspace_id, "staff_admin")
        require_module(asset.makerspace_id, "asset_units")
        require_action(request.user, rbac.Action.EDIT_INVENTORY, asset.makerspace_id)
        try:
            with transaction.atomic():
                _lock_inventory_edit(request, asset)
                retired = availability.retire_asset(asset, request.user)
                data = InventoryAssetAdminSerializer(retired).data
        except availability.InsufficientStock as exc:
            raise AssetRetireRefused(str(exc)) from exc
        return Response(data)

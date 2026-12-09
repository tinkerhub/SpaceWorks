from django.db import transaction
from apps.object_storage_lifecycle import storage_lifecycle
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers
from rest_framework.exceptions import PermissionDenied

from apps.admin_api.permissions import IsActiveStaff
from apps.audit import services as audit
from apps.makerspaces.guards import require_module, require_module_locked
from apps.makerspaces.models import Makerspace
from apps.procurement.serializers import ToBuyItemSerializer
from apps.procurement import access
from apps.procurement.models import ToBuyItem
from apps.procurement.lifecycle import (
    has_keyed_inventory_receipt, purchase_snapshot, validate_purchase_change, validate_purchase_deletion,
)
from apps.procurement.services import stamp_status_change
from apps.procurement.views_common import (
    KIND_PARAM,
    MODULE_KEY,
    PROCUREMENT_ERROR_RESPONSES,
    STATUS_PARAM,
    apply_status_filter,
    list_limit,
    receipt_queryset_related,
)


STRICT_LIFECYCLE_PARAM = OpenApiParameter(
    "strict_lifecycle", OpenApiTypes.BOOL, OpenApiParameter.QUERY,
    description="Require sequential purchase states and retain received purchases.",
)


def _strict_lifecycle(request):
    try:
        return serializers.BooleanField().run_validation(
            request.query_params.get("strict_lifecycle", "false"),
        )
    except serializers.ValidationError as exc:
        raise serializers.ValidationError({"strict_lifecycle": exc.detail}) from exc


@extend_schema(tags=["Procurement"])
class ToBuyListCreateView(generics.ListCreateAPIView):
    serializer_class = ToBuyItemSerializer
    permission_classes = [IsActiveStaff]
    pagination_class = None

    def get_queryset(self):
        makerspace_id = self.kwargs["makerspace_id"]
        require_module(get_object_or_404(Makerspace, pk=makerspace_id), MODULE_KEY)
        limit = list_limit(self.request)
        queryset = access.scope_items(ToBuyItem.objects.all(), self.request.user, makerspace_id)
        queryset = apply_status_filter(queryset, self.request)
        return receipt_queryset_related(queryset).order_by("-created_at", "-id")[:limit]

    @extend_schema(
        summary="List to-buy items for a makerspace",
        parameters=[OpenApiParameter("limit", OpenApiTypes.INT, OpenApiParameter.QUERY), STATUS_PARAM],
        responses={200: ToBuyItemSerializer(many=True), **PROCUREMENT_ERROR_RESPONSES},
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(summary="Add a to-buy item", parameters=[KIND_PARAM, STRICT_LIFECYCLE_PARAM], responses={201: ToBuyItemSerializer, **PROCUREMENT_ERROR_RESPONSES})
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    @transaction.atomic
    def perform_create(self, serializer):
        makerspace_id = self.kwargs["makerspace_id"]
        makerspace = get_object_or_404(Makerspace, pk=makerspace_id)
        makerspace = require_module_locked(makerspace, MODULE_KEY)
        if not access.can_use(self.request.user, makerspace_id):
            raise PermissionDenied()
        kind = access.derive_kind(
            self.request.user,
            makerspace_id,
            self.request.query_params.get("kind"),
        )
        machine_type = serializer.validated_data.get("machine_type")
        access.validate_machine_type(
            self.request.user,
            makerspace_id,
            kind,
            machine_type,
        )
        if _strict_lifecycle(self.request):
            validate_purchase_change(None, serializer.validated_data)
        item = serializer.save(
            makerspace=makerspace,
            kind=kind,
            created_by=self.request.user,
        )
        stamp_status_change(item, self.request.user, None)
        audit.record(
            self.request.user,
            "procurement.item_added",
            makerspace=makerspace,
            target=item,
            meta={"after": purchase_snapshot(item)},
        )


@extend_schema(tags=["Procurement"])
class ToBuyDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ToBuyItemSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_queryset(self):
        makerspace_id = ToBuyItem.objects.filter(
            pk=self.kwargs.get("pk")
        ).values_list("makerspace_id", flat=True).first()
        queryset = receipt_queryset_related(ToBuyItem.objects.all())
        if makerspace_id is None:
            return queryset.none()
        return access.scope_items(
            queryset,
            self.request.user,
            makerspace_id,
        )

    def get_object(self):
        obj = super().get_object()
        require_module(obj.makerspace, MODULE_KEY)
        return get_object_or_404(
            access.scope_items(
                receipt_queryset_related(ToBuyItem.objects.all()),
                self.request.user,
                obj.makerspace_id,
            ),
            pk=obj.pk,
        )

    def _assert_can_manage(self, item):
        if not access.can_manage_kind(self.request.user, item.makerspace_id, item.kind):
            raise PermissionDenied()

    @extend_schema(summary="Retrieve a to-buy item", responses={200: ToBuyItemSerializer, **PROCUREMENT_ERROR_RESPONSES})
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(summary="Update a to-buy item", parameters=[STRICT_LIFECYCLE_PARAM], request=ToBuyItemSerializer, responses={200: ToBuyItemSerializer, **PROCUREMENT_ERROR_RESPONSES})
    def patch(self, request, *args, **kwargs):
        return super().patch(request, *args, **kwargs)

    @extend_schema(summary="Delete a to-buy item", parameters=[STRICT_LIFECYCLE_PARAM], responses={204: None, **PROCUREMENT_ERROR_RESPONSES})
    def delete(self, request, *args, **kwargs):
        return super().delete(request, *args, **kwargs)

    @transaction.atomic
    def perform_update(self, serializer):
        makerspace = require_module_locked(serializer.instance.makerspace_id, MODULE_KEY)
        get_object_or_404(
            ToBuyItem.objects.select_for_update(),
            pk=serializer.instance.pk,
            makerspace=makerspace,
        )
        # Re-resolve scope after waiting, then save against this fresh row rather
        # than the instance DRF read before validation and lock acquisition.
        serializer.instance = self.get_object()
        serializer.instance.makerspace = makerspace
        self._assert_can_manage(serializer.instance)
        machine_type = serializer.validated_data.get(
            "machine_type", serializer.instance.machine_type
        )
        access.validate_machine_type(
            self.request.user,
            serializer.instance.makerspace_id,
            serializer.instance.kind,
            machine_type,
        )
        access.validate_machine_type_provenance(serializer.instance, machine_type)
        if _strict_lifecycle(self.request) or has_keyed_inventory_receipt(serializer.instance):
            validate_purchase_change(serializer.instance, serializer.validated_data)
        before = purchase_snapshot(serializer.instance)
        item = serializer.save()
        stamp_status_change(item, self.request.user, before["status"])
        audit.record(
            self.request.user,
            "procurement.item_updated",
            makerspace=item.makerspace,
            target=item,
            meta={"before": before, "after": purchase_snapshot(item)},
        )

    def perform_destroy(self, instance):
        with storage_lifecycle(instance.makerspace_id) as guard:
            with transaction.atomic():
                makerspace = require_module_locked(instance.makerspace_id, MODULE_KEY, no_key=True)
                instance = get_object_or_404(access.scope_items(
                    ToBuyItem.objects.select_for_update(), self.request.user, makerspace.pk,
                ), pk=instance.pk)
                self._assert_can_manage(instance)
                if _strict_lifecycle(self.request) or has_keyed_inventory_receipt(instance):
                    validate_purchase_deletion(instance)
                audit.record(
                    self.request.user,
                    "procurement.item_removed",
                    makerspace=instance.makerspace,
                    target=instance,
                    meta={"before": purchase_snapshot(instance)},
                )
                guard.verify()
                instance._storage_guard = guard
                instance.delete()


__all__ = [
    "KIND_PARAM",
    "MODULE_KEY",
    "PROCUREMENT_ERROR_RESPONSES",
    "STATUS_PARAM",
    "ToBuyDetailView",
    "ToBuyListCreateView",
    "receipt_queryset_related",
]

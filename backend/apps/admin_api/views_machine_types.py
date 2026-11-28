from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff
from apps.admin_api.serializers_machine_types import MachineTypeAccessSerializer, MachineTypeSettingsSerializer
from apps.audit import services as audit
from apps.machines import access, role_scope
from apps.machines.models import Machine, MachineType
from apps.machines.serializers import (
    MachineTypeCreateSerializer,
    MachineTypeSerializer,
    MachineTypeUpdateSerializer,
)
from apps.machines.type_settings import effective_type_config, effective_type_configs, settings_from_config
from apps.machines.type_settings_service import assert_settings_change_allowed, lock_type_pools, set_type_override
from apps.makerspaces.guards import require_module
from apps.makerspaces.models import Makerspace


def _type_context(makerspace_id, machine_types):
    """Serializer context with every type's effective settings resolved in one query."""
    configs = effective_type_configs(machine_types, makerspace_id)
    return {
        "makerspace_id": makerspace_id,
        "_effective_type_configs": {(pk, makerspace_id): config for pk, config in configs.items()},
    }


class MachineTypeListCreateView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=['Admin machines'],
        summary='List machine types for a makerspace',
        request=None,
        responses={200: MachineTypeAccessSerializer(many=True)},
    )
    def get(self, request, makerspace_id, *args, **kwargs):
        require_module(makerspace_id, 'machines')
        if not access.can_see_machines(request.user, makerspace_id):
            raise PermissionDenied()
        applicable = list(MachineType.objects.filter(
            Q(makerspace__isnull=True) | Q(makerspace_id=makerspace_id)
        ))
        manage_granted = rbac.can(
            request.user, rbac.Action.MANAGE_MACHINES, makerspace_id
        )
        machine_scope = role_scope.manage_scope_for(request.user, makerspace_id)
        direct_actions = {
            action
            for action in {row.managing_action for row in applicable if row.managing_action}
            if rbac.can(request.user, action, makerspace_id)
            and role_scope.grants_directly(request.user, makerspace_id, action)
        }

        if manage_granted and machine_scope is role_scope.EXEMPT:
            reachable_ids = {row.pk for row in applicable}
        else:
            linked_type_ids = machine_scope[0] if manage_granted else frozenset()
            reachable_ids = set(linked_type_ids)
            reachable_ids.update(
                access.scope_machines_for_actor(
                    request.user,
                    Machine.objects.filter(makerspace_id=makerspace_id),
                ).values_list("machine_type_id", flat=True)
            )
            reachable_ids.update(
                row.pk for row in applicable if row.managing_action in direct_actions
            )

        rows = [row for row in applicable if row.pk in reachable_ids]
        for row in rows:
            row.can_create_machine = (
                manage_granted
                and role_scope.scope_covers_type(machine_scope, row)
            ) or row.managing_action in direct_actions
            # Type-wide stock needs the same whole-type authority as registering a machine
            # (`consumable_scope.can_manage_type_pools`), batched here like the flag above.
            row.can_manage_type_pools = row.can_create_machine
        return Response(MachineTypeAccessSerializer(rows, many=True, context={**_type_context(makerspace_id, rows), "request": request}).data)

    @extend_schema(
        tags=['Admin machines'],
        summary='Create a custom machine type',
        request=MachineTypeCreateSerializer,
        responses={
            201: MachineTypeSerializer,
            400: OpenApiResponse(description='Invalid machine type.'),
        },
    )
    def post(self, request, makerspace_id, *args, **kwargs):
        require_module(makerspace_id, 'machines')
        if not rbac.is_space_manager_identity(request.user, makerspace_id):
            raise PermissionDenied()
        serializer = MachineTypeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        slug = serializer.validated_data.get("slug")
        if MachineType.objects.filter(makerspace_id=makerspace_id, slug=slug).exists():
            raise ValidationError({"slug": "A machine type with this slug already exists."})
        machine_type = MachineType.objects.create(
            makerspace_id=makerspace_id,
            is_builtin=False,
            managing_action='',
            **serializer.validated_data,
        )
        audit.record(
            request.user,
            'machine_type.created',
            makerspace=machine_type.makerspace,
            target=machine_type,
            target_type='machine_type',
        )
        return Response(
            MachineTypeSerializer(machine_type).data,
            status=status.HTTP_201_CREATED,
        )


class MachineTypeDetailView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=['Admin machines'],
        summary='Update a custom machine type',
        request=MachineTypeUpdateSerializer,
        responses={
            200: MachineTypeSerializer,
            400: OpenApiResponse(description='Invalid or built-in machine type.'),
            403: OpenApiResponse(description='Machine management permission required.'),
            404: OpenApiResponse(description='Machine type not found.'),
        },
    )
    def patch(self, request, makerspace_id, pk, *args, **kwargs):
        require_module(makerspace_id, 'machines')
        if not rbac.is_space_manager_identity(request.user, makerspace_id):
            raise PermissionDenied()
        machine_type = get_object_or_404(
            MachineType.objects.filter(
                Q(makerspace_id=makerspace_id) | Q(makerspace__isnull=True)
            ),
            pk=pk,
        )
        if machine_type.is_builtin or machine_type.makerspace_id is None:
            raise ValidationError('Built-in machine types cannot be changed.')

        serializer = MachineTypeUpdateSerializer(
            machine_type,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                if "capability_config" in serializer.validated_data:
                    locked = MachineType.objects.select_for_update().get(pk=machine_type.pk)
                    # Same serialization as `set_type_override`: without the pool locks a
                    # job could reserve in the old unit between this check and the save.
                    lock_type_pools(locked, makerspace_id)
                    assert_settings_change_allowed(
                        machine_type, makerspace_id,
                        effective_type_config(locked, makerspace_id),
                        settings_from_config(serializer.validated_data["capability_config"]),
                    )
                machine_type = serializer.save()
                audit.record(
                    request.user,
                    'machine_type.updated',
                    makerspace=machine_type.makerspace,
                    target=machine_type,
                    target_type='machine_type',
                )
        except IntegrityError:
            raise ValidationError(
                'A machine type with this name or slug already exists in this makerspace.'
            )
        return Response(MachineTypeSerializer(machine_type).data)


class MachineTypeSettingsView(APIView):
    """A built-in type's metering unit, booking and consumables switch for ONE makerspace."""

    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=['Admin machines'],
        summary="Set a built-in machine type's settings for this makerspace",
        description=(
            "Overrides metering_unit, requires_booking and uses_consumables of a global built-in "
            "type in this makerspace only; other makerspaces are unaffected. A null value restores "
            "the built-in setting. Custom types are edited through the type itself. A unit change "
            "is refused while the type has active pools in another unit or jobs in progress or "
            "holding reserved stock here."
        ),
        request=MachineTypeSettingsSerializer,
        responses={
            200: MachineTypeSerializer,
            400: OpenApiResponse(description='Invalid setting, custom type, or the type has pools or jobs in flight.'),
            403: OpenApiResponse(description='Space-manager identity required.'),
            404: OpenApiResponse(description='Machine type not found.'),
        },
    )
    def put(self, request, makerspace_id, pk, *args, **kwargs):
        require_module(makerspace_id, 'machines')
        if not rbac.is_space_manager_identity(request.user, makerspace_id):
            raise PermissionDenied()
        makerspace = get_object_or_404(
            rbac.scope_by_makerspace(request.user, Makerspace.objects.all(), makerspace_field='id'), pk=makerspace_id
        )
        machine_type = get_object_or_404(
            MachineType.objects.filter(Q(makerspace_id=makerspace_id) | Q(makerspace__isnull=True)), pk=pk
        )
        serializer = MachineTypeSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_type_override(machine_type, makerspace, request.user, serializer.validated_data)
        return Response(MachineTypeSerializer(machine_type, context={"makerspace_id": makerspace.pk}).data)

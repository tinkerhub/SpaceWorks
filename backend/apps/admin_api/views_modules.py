"""Superadmin module install/uninstall surface.

**Superadmin only, and that is not an oversight.** `enabled_modules` is superadmin-owned
by existing design -- a staff PATCH carrying it is a hard 403 -- because a module set is
what the operator sells or supports, not what a tenant helps themselves to. This view
gives that owner a real UI instead of the shell, without widening who holds the power.

The Space Manager keeps the surface they already own: `enabled_features`, edited from the
makerspace settings panel.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.admin_api.permissions import IsActiveSuperAdmin
from apps.makerspaces.module_groups import deployment_app_status, grouped_module_status
from apps.makerspaces.module_install import (
    ModuleInstallError,
    install_module,
    uninstall_module,
)
from apps.makerspaces.module_profiles import PROFILES
from apps.makerspaces.servability import servable_queryset
from apps.tenant_migration.gate_runtime import assert_write_allowed

class ModuleActionSerializer(serializers.Serializer):
    """The one field either mutation takes.

    A real class rather than `inline_serializer`, which returns an *instance* and so
    cannot be called with `data=` at request time.
    """

    key = serializers.CharField()


def _makerspace(makerspace_id, *, lock=False):
    # Archived spaces are excluded everywhere but /control/, and installing a module on
    # one would be a change nobody can see the effect of. A space that has blocked
    # superadmin access is hard-hidden too: this is a global superpower, which even a
    # superadmin holding a membership there does not keep (same 404 as staff revoke).
    rows = servable_queryset().filter(superadmin_access_enabled=True)
    if lock:
        rows = rows.select_for_update()
    return get_object_or_404(rows, pk=makerspace_id)


@transaction.atomic
def _change_module(makerspace, key, actor, operation):
    assert_write_allowed(makerspace.pk)
    locked = _makerspace(makerspace.pk, lock=True)
    return locked, operation(locked, key, actor=actor)


class ModuleGroupListView(APIView):
    permission_classes = [IsActiveSuperAdmin]

    @extend_schema(
        tags=["Platform"],
        summary="List module groups and their install state for a makerspace",
        responses={200: OpenApiResponse(description="Grouped module status.")},
    )
    def get(self, request, makerspace_id):
        makerspace = _makerspace(makerspace_id)
        return Response(
            {
                "groups": grouped_module_status(makerspace),
                "deployment": deployment_app_status(),
                "profiles": [
                    {"key": key, "description": description}
                    for key, description in sorted(PROFILES.items())
                ],
            }
        )


class ModuleInstallView(APIView):
    permission_classes = [IsActiveSuperAdmin]

    @extend_schema(
        tags=["Platform"],
        summary="Install a module and everything it requires",
        request=ModuleActionSerializer,
        responses={
            200: OpenApiResponse(description="Keys newly installed."),
            400: OpenApiResponse(description="Unknown module, or not shipped by this deployment."),
            404: OpenApiResponse(description="The makerspace is unavailable to this operator."),
        },
    )
    def post(self, request, makerspace_id):
        makerspace = _makerspace(makerspace_id)
        serializer = ModuleActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            makerspace, added = _change_module(
                makerspace, serializer.validated_data["key"], request.user, install_module,
            )
        except ModuleInstallError as exc:
            # 400 with the service's own message: it already explains *why* (unknown key,
            # tombstoned app, required by another module), and rewording it here would
            # give the operator less than the CLI does.
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"installed": added, "groups": grouped_module_status(makerspace)})


class ModuleUninstallView(APIView):
    permission_classes = [IsActiveSuperAdmin]

    @extend_schema(
        tags=["Platform"],
        summary="Uninstall a module, keeping its data",
        description=(
            "Clears the capability key only. Rows, uploads and history are retained and "
            "reinstalling restores every surface. Destroying the data is a separate, "
            "irreversible step (`purge_module_data`) that is deliberately CLI-only."
        ),
        request=ModuleActionSerializer,
        responses={
            200: OpenApiResponse(description="Keys uninstalled."),
            400: OpenApiResponse(description="Core module, or required by an installed module."),
            404: OpenApiResponse(description="The makerspace is unavailable to this operator."),
        },
    )
    def post(self, request, makerspace_id):
        makerspace = _makerspace(makerspace_id)
        serializer = ModuleActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            makerspace, removed = _change_module(
                makerspace, serializer.validated_data["key"], request.user, uninstall_module,
            )
        except ModuleInstallError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"uninstalled": removed, "groups": grouped_module_status(makerspace)})

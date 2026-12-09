from django.db import transaction
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.accounts.models import User
from apps.admin_api.permissions import IsActiveStaff, staff_list_makerspace_filter
from apps.admin_api.services_staff import attach_staff_membership
from apps.admin_api.serializers_users import (
    AuditLogSerializer,
    StaffCreateSerializer,
    StaffMembershipSerializer,
)
from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.makerspaces import membership_services
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.makerspaces.origin_scope import (
    AMBIGUOUS_STAFF_ORIGIN_SCOPE,
    NO_STAFF_ORIGIN_SCOPE,
    staff_origin_scope,
)
from apps.makerspaces.servability import is_servable

# Roles a Space Manager (MANAGE_MAKERSPACE holder, non-superadmin) may assign, list, and
# revoke within their own makerspace scope. Deliberately excludes SPACE_MANAGER: an SM must
# never create another Space Manager or escalate toward superadmin (Part I non-escalation
# guard). Creating/assigning SPACE_MANAGER and every restrict/restore/reset existential
# guard stay superadmin-only.
#
# Only the roles still mounted as fixed-role routes. PRINT_MANAGER is absent because its
# route is gone, and GUEST_ADMIN because the enum member itself is gone. This asks what a
# Space Manager may *create*; `services_staff._is_superadmin_only_membership` asks what one
# may modify over an existing membership, and answers it by action rather than by label.
_SM_DELEGABLE_ROLES = (
    MakerspaceMembership.Role.INVENTORY_MANAGER,
    MakerspaceMembership.Role.MACHINE_MANAGER,
)


@extend_schema(tags=["Admin users"], summary="List or create staff memberships")
class StaffListCreateView(generics.ListCreateAPIView):
    serializer_class = StaffMembershipSerializer
    permission_classes = [IsActiveStaff]

    def get_queryset(self):
        target_role = self.kwargs["role"]
        scope = rbac.makerspaces_for_action(self.request.user, rbac.Action.MANAGE_STAFF)
        queryset = MakerspaceMembership.objects.select_related("user", "makerspace").filter(
            role=target_role
        )
        # On a tenant's own frontend domain this deployment-wide listing collapses to that
        # one makerspace, whatever else the actor (a superadmin, say) could see elsewhere.
        # The origin permission admits this route without a target ONLY because of this.
        origin = staff_origin_scope(self.request)
        if origin is AMBIGUOUS_STAFF_ORIGIN_SCOPE:
            return queryset.none()
        if origin is not NO_STAFF_ORIGIN_SCOPE:
            queryset = queryset.filter(makerspace_id=origin)
        if scope is rbac.ALL:
            queryset = rbac.hide_from_superadmin(
                self.request.user,
                queryset,
                field="makerspace_id",
            )
            return queryset.order_by("user__username")
        if target_role in _SM_DELEGABLE_ROLES:
            manage_scope = rbac.makerspaces_for_action(
                self.request.user,
                rbac.Action.MANAGE_MAKERSPACE,
            )
            if manage_scope is rbac.ALL:
                return queryset.order_by("user__username")
            return queryset.filter(makerspace_id__in=manage_scope).order_by(
                "user__username"
            )
        return queryset.none()

    @extend_schema(request=StaffCreateSerializer, responses=StaffMembershipSerializer)
    def create(self, request, *args, **kwargs):
        serializer = StaffCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target_role = self.kwargs["role"]
        if data["role"] != target_role:
            raise ValidationError({"role": "Role does not match endpoint."})
        makerspace_id = data["makerspace_id"]
        if not _can_create_staff_role(request.user, target_role, makerspace_id):
            raise PermissionDenied()
        makerspace = Makerspace.objects.filter(pk=makerspace_id).first()
        if not makerspace:
            raise ValidationError({"makerspace_id": "Makerspace does not exist."})
        # An archived makerspace is soft-deleted / operationally unreachable; never attach
        # new staff to it (the superadmin branch of _can_create_staff_role bypasses rbac scope).
        if not is_servable(makerspace):
            raise ValidationError({"makerspace_id": "Makerspace is archived."})
        role = MakerspaceRole.objects.get(
            makerspace=makerspace, legacy_role=target_role
        )
        with transaction.atomic():
            # Makerspace row first (the attach service's lock order), so the prior role
            # read below cannot race another attach to the same makerspace.
            Makerspace.objects.select_for_update().get(pk=makerspace.pk)
            previous_role_id = (
                MakerspaceMembership.objects.filter(
                    makerspace=makerspace, user__username=data["username"]
                )
                .values_list("assigned_role_id", flat=True)
                .first()
            )
            membership, created, is_break_glass = attach_staff_membership(
                actor=request.user,
                makerspace=makerspace,
                role=role,
                username=data["username"],
                email=data.get("email", ""),
                first_name=data.get("first_name", ""),
                last_name=data.get("last_name", ""),
                password=data.get("password", ""),
            )
            audit.record(
                request.user,
                (
                    "superadmin.break_glass_space_manager_created"
                    if is_break_glass
                    else "staff.created" if created else "staff.membership_updated"
                ),
                makerspace=membership.makerspace,
                target=membership.user,
                meta={
                    "membership_role": target_role,
                    "role_id": membership.assigned_role_id,
                    "granted_actions": sorted(membership.assigned_role.granted_actions),
                    **({} if created else {"previous_role_id": previous_role_id}),
                },
            )
        return Response(StaffMembershipSerializer(membership).data, status=201)


def _can_create_staff_role(user, target_role, makerspace_id):
    if user.is_superuser or user.role == User.Role.SUPERADMIN:
        if rbac._id_in(makerspace_id, rbac.superadmin_hidden_makerspace_ids()):
            return target_role == MakerspaceMembership.Role.SPACE_MANAGER
        return True
    if target_role not in _SM_DELEGABLE_ROLES:
        return False
    return rbac.can(user, rbac.Action.MANAGE_MAKERSPACE, makerspace_id)


@extend_schema(
    tags=["Admin users"],
    summary="Revoke a staff membership",
    responses={204: None},
)
class MembershipRevokeView(APIView):
    """Revoke a single makerspace membership (un-assign a delegable role).

    Scope contract (mirrors the create path's non-escalation model): a Space Manager may
    revoke ONLY delegable-role memberships within their MANAGE_MAKERSPACE scope; a superadmin
    may revoke any, except inside a superadmin-hidden makerspace (governance hard-block ->
    404). 404-before-403: out-of-scope existence is hidden as 404, a delegable-scope actor
    aiming at a SPACE_MANAGER gets 403.
    """

    permission_classes = [IsActiveStaff]

    def delete(self, request, pk):
        actor = request.user
        is_superadmin = actor.is_superuser or actor.role == User.Role.SUPERADMIN
        membership = (
            MakerspaceMembership.objects.select_related("makerspace", "user", "assigned_role")
            .filter(pk=pk)
            .first()
        )
        if membership is None:
            raise Http404
        if is_superadmin:
            if rbac._id_in(membership.makerspace_id, rbac.superadmin_hidden_makerspace_ids()):
                raise Http404
        else:
            if not rbac.can(actor, rbac.Action.MANAGE_MAKERSPACE, membership.makerspace_id):
                raise Http404
            if rbac.Action.MANAGE_MAKERSPACE in rbac.actions_for_membership(membership):
                raise PermissionDenied("Only a superadmin can revoke a Space Manager membership.")
        # Revoke, never delete: the shared service ends presence sessions, cancels pending
        # dues and open membership requests, keeps the row (and its PROTECT-referenced
        # history) and re-checks the Space Manager guard under the makerspace-first locks,
        # so a concurrent promotion still cannot slip past it.
        with transaction.atomic():
            makerspace = Makerspace.objects.select_for_update(no_key=True).get(
                pk=membership.makerspace_id,
            )
            if is_superadmin and not makerspace.superadmin_access_enabled:
                raise Http404
            if not is_superadmin and not rbac.can(actor, rbac.Action.MANAGE_MAKERSPACE, makerspace.pk):
                raise Http404
            membership = MakerspaceMembership.objects.select_for_update(of=("self",)).select_related(
                "assigned_role", "user",
            ).filter(pk=pk, makerspace=makerspace).first()
            if membership is None:
                raise Http404
            before = membership.status
            assigned_role = membership.assigned_role
            revoked = membership_services.revoke_membership(actor, membership)
            if before == revoked.status:
                return Response(status=204)
            audit.record(
                actor,
                "staff.membership_revoked",
                makerspace=makerspace,
                target=membership.user,
                meta={
                    "membership_role": membership.role,
                    "assigned_role_id": assigned_role.id if assigned_role else None,
                    "assigned_role_name": assigned_role.name if assigned_role else None,
                    "before": {"status": before},
                    "after": {"status": revoked.status},
                },
            )
        return Response(status=204)


class AuditLogPagination(PageNumberPagination):
    page_size = 24


@extend_schema(tags=["Admin users"], summary="List audit log entries", parameters=[
    OpenApiParameter("makerspace", int, OpenApiParameter.QUERY), OpenApiParameter("action", str, OpenApiParameter.QUERY),
    OpenApiParameter("makerspace_id", int, OpenApiParameter.QUERY),
    OpenApiParameter("target_type", str, OpenApiParameter.QUERY), OpenApiParameter("target_id", str, OpenApiParameter.QUERY),
])
class AuditLogListView(generics.ListAPIView):
    serializer_class = AuditLogSerializer
    permission_classes = [IsActiveStaff]
    pagination_class = AuditLogPagination

    def get_queryset(self):
        queryset = AuditLog.objects.select_related("actor", "makerspace").order_by("-created_at")
        queryset = rbac.scope_by_action(self.request.user, rbac.Action.VIEW_AUDIT, queryset)
        queryset = rbac.hide_from_superadmin(self.request.user, queryset, field="makerspace_id")
        archived = rbac.archived_makerspace_ids()
        if archived:
            queryset = queryset.exclude(makerspace_id__in=archived)
        makerspace_id = staff_list_makerspace_filter(self.request)
        action = self.request.query_params.get("action")
        target_type, target_id = (
            self.request.query_params.get("target_type"),
            self.request.query_params.get("target_id"),
        )
        filters = {}
        if makerspace_id:
            filters["makerspace_id"] = makerspace_id
        if action:
            filters["action"] = action
        if target_type:
            filters["target_type"] = target_type
        if target_id:
            filters["target_id"] = target_id
        if filters:
            queryset = queryset.filter(**filters)
        return queryset

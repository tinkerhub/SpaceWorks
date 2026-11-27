"""The member-area queue for delegated verifiers (`MakerspaceMembership.can_verify`).

A manager can hand a trusted member the verifier capability, and the verify/unverify
services already accept that delegate -- but the only list of who still needs verifying
was the staff roster, which requires `manage_makerspace`. A delegate therefore held an
authority with no screen to use it from. These two routes are that screen's backend:
a list of the space's unverified active members and a verify action, both scoped to the
one makerspace where the caller holds the capability.

Deliberately minimal PII: a verifier needs to recognise the person in front of them,
so the row carries a display name and username, never an email or phone.
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import active_user
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.makerspaces.guards import require_module
from apps.makerspaces.membership_services import verify_member
from apps.makerspaces.models import MakerspaceMembership
from apps.makerspaces.servability import servable_queryset

ERRORS = {400: ErrorSerializer, 401: ErrorSerializer, 403: ErrorSerializer, 404: ErrorSerializer}


class MemberPendingVerificationSerializer(serializers.Serializer):
    membership_id = serializers.IntegerField()
    username = serializers.CharField()
    display_name = serializers.CharField(allow_blank=True)
    activated_at = serializers.DateTimeField(allow_null=True)


class MemberPendingVerificationPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = MemberPendingVerificationSerializer(many=True)


VerifiedSerializer = inline_serializer("MemberVerificationResult", {
    "membership_id": serializers.IntegerField(),
    "verified_at": serializers.DateTimeField(),
})


class _Pagination(PageNumberPagination):
    page_size = 24


def _verifier_makerspace(user, makerspace_id):
    """The makerspace, if `user` may verify there; 404 for a space they cannot see.

    Same authority `membership_verification._verification_target` re-checks under its
    locks: a manager, or an active member holding `can_verify`. The service stays the
    authority; this read only decides who sees the queue.
    """
    if not active_user(user):
        raise PermissionDenied()
    makerspace = get_object_or_404(servable_queryset(), pk=makerspace_id)
    require_module(makerspace, "membership")
    delegate = MakerspaceMembership.objects.filter(
        makerspace=makerspace, user=user, status="active", can_verify=True,
    ).exists()
    if not delegate and not rbac.can(user, rbac.Action.MANAGE_MAKERSPACE, makerspace.pk):
        raise PermissionDenied()
    return makerspace


class MemberPendingVerificationListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Memberships"], responses={200: MemberPendingVerificationPageSerializer, **ERRORS})
    def get(self, request, makerspace_id):
        makerspace = _verifier_makerspace(request.user, makerspace_id)
        queryset = (
            MakerspaceMembership.objects.filter(
                makerspace=makerspace, status="active", verified_at__isnull=True,
                user__is_active=True,
            )
            # A delegate may never verify themselves (the service refuses it), so their
            # own row is not offered as a thing to do.
            .exclude(user=request.user)
            .select_related("user")
            .order_by("activated_at", "id")
        )
        pager = _Pagination()
        page = pager.paginate_queryset(queryset, request, view=self)
        return pager.get_paginated_response([
            {
                "membership_id": row.pk,
                "username": row.user.username,
                "display_name": row.user.display_name,
                "activated_at": row.activated_at,
            }
            for row in page
        ])


class MemberVerifyView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["Memberships"], request=None, responses={200: VerifiedSerializer, **ERRORS})
    def post(self, request, makerspace_id, membership_id):
        makerspace = _verifier_makerspace(request.user, makerspace_id)
        target = get_object_or_404(
            MakerspaceMembership.objects.filter(makerspace=makerspace), pk=membership_id
        )
        # Locked, re-authorized and audited (`membership.verified`) inside the service.
        verified = verify_member(request.user, target)
        return Response({"membership_id": verified.pk, "verified_at": verified.verified_at})

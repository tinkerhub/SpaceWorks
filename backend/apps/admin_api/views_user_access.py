from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.admin_api.permissions import (
    IsActiveStaff,
    IsActiveSuperAdmin,
)
from apps.admin_api.serializers_users import (
    ResetPasswordRequestSerializer,
    ResetPasswordResponseSerializer,
    RestrictUserSerializer,
    UserSerializer,
)
from apps.admin_api.services_user_access import change_user_access, reset_user_password
from apps.openapi import RESTRICT_USER_EXAMPLE


class RestrictUserView(APIView):
    permission_classes = [IsActiveSuperAdmin]

    @extend_schema(
        tags=["Admin users"],
        summary="Restrict or suspend a user",
        request=RestrictUserSerializer,
        responses={200: UserSerializer},
        examples=[RESTRICT_USER_EXAMPLE],
    )
    def post(self, request, pk, *args, **kwargs):
        user = change_user_access(request.user, pk, data=request.data)
        return Response(UserSerializer(user).data)


class ResetUserPasswordView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin users"],
        summary="Reset a staff user's password (temp + force change)",
        request=ResetPasswordRequestSerializer,
        responses={
            200: ResetPasswordResponseSerializer,
            400: OpenApiResponse(description="Invalid password or self-targeted reset."),
        },
    )
    def post(self, request, pk, *args, **kwargs):
        result = reset_user_password(
            request.user,
            pk,
            data=request.data,
        )
        return Response(
            ResetPasswordResponseSerializer(
                {
                    "username": result.user.username,
                    "temporary_password": result.temporary_password,
                }
            ).data
        )


class RestoreUserAccessView(APIView):
    permission_classes = [IsActiveSuperAdmin]

    @extend_schema(tags=["Admin users"], summary="Restore user access", request=None, responses={200: UserSerializer})
    def post(self, request, pk, *args, **kwargs):
        user = change_user_access(request.user, pk, User.AccessStatus.ACTIVE)
        return Response(UserSerializer(user).data)

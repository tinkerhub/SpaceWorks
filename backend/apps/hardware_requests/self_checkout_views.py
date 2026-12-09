from collections.abc import Mapping

from django.conf import settings
from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.apiclients.throttling import MemberPrincipalRateThrottle
from apps.audit import services as audit
from apps.checkin.principal import resolve_request_principal
from apps.checkin.throttles import CheckinMidReturnThrottle, CheckinMidReturnUploadThrottle, CheckinMidUploadThrottle
from apps.hardware_requests import checkin_submit, self_checkout_workflow
from apps.hardware_requests.self_checkout_admission import has_outstanding_public_loan, recheck_policy
from apps.hardware_requests.self_checkout_standing import require_borrowing_standing, require_return_standing
from apps.hardware_requests.self_checkout_serializers import (
    PublicToolCheckoutSerializer,
    PublicToolEvidenceUrlRequestSerializer,
    PublicToolLoanSerializer,
    PublicToolReturnAccessSerializer,
    PublicToolScanSerializer,
)
from apps.hardware_requests.view_helpers import PUBLIC_ERROR_RESPONSES
from apps.evidence.models import EvidencePhoto
from apps.evidence.responses import storage_unavailable_response
from apps.evidence.serializers import EvidenceUrlResponseSerializer
from apps.evidence.storage import StorageUnavailable, evidence_object_key, presigned_upload
from apps.makerspaces.lookup import get_public_makerspace
from apps.makerspaces.models import Makerspace
from apps.makerspaces.guards import require_feature, require_feature_locked
from apps.makerspaces.platform import feature_enabled
from apps.makerspaces.request_access import checkin_requests_allowed
from apps.makerspaces.servability import is_servable
from apps.presence.guard import (
    MemberPresenceRequired, PresenceRequired, WaiverAcceptanceRequired,
    require_active_member_presence,
)
from apps.openapi import (
    PUBLIC_API_AUTH_PARAMETERS,
    PUBLIC_TOOL_CHECKOUT_EXAMPLE,
    PUBLIC_TOOL_SCAN_EXAMPLE,
)


class PublicToolEvidenceUploadUrlView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [MemberPrincipalRateThrottle]
    throttle_scope = "public_tool_checkout"

    @extend_schema(
        tags=["Public requests"],
        summary="Create a public self-checkout evidence upload URL",
        auth=[{"jwtAuth": []}, {}],
        parameters=PUBLIC_API_AUTH_PARAMETERS,
        request=PublicToolEvidenceUrlRequestSerializer,
        responses={201: EvidenceUrlResponseSerializer, **PUBLIC_ERROR_RESPONSES},
    )
    def post(self, request, makerspace_slug, *args, **kwargs):
        makerspace = get_public_makerspace(makerspace_slug)
        checkin_submission = checkin_requests_allowed(makerspace)
        # A restricted borrower may still photograph a RETURN (see the return view); the
        # issue photo is the first step of new borrowing and stays refused. Read from the
        # raw body so the member guard keeps running before validation; the serializer's
        # choice field then admits only a genuine "return".
        returning = (
            isinstance(request.data, Mapping)
            and request.data.get("evidence_type") == EvidencePhoto.EvidenceType.RETURN
        )
        if not returning:
            require_feature(makerspace, "inventory.self_checkout")
        if not checkin_submission:
            if not request.user.is_authenticated:
                raise NotAuthenticated()
            require_active_member_presence(
                request.user, makerspace, allow_restricted=returning
            )
        serializer = PublicToolEvidenceUrlRequestSerializer(
            data=request.data,
            context={"checkin_submission": checkin_submission},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data["content_type"] not in settings.EVIDENCE_ALLOWED_MIME:
            raise ValidationError({"content_type": "Unsupported evidence content type."})
        principal = resolve_request_principal(
            makerspace,
            request,
            mid=checkin_submit.require_mid(data) if checkin_submission else None,
            typed_name=data.get("name", ""),
            view=self,
            throttles=(CheckinMidReturnUploadThrottle if returning else CheckinMidUploadThrottle,),
            allow_restricted=returning,
        )
        actor = principal.user if principal is not None else request.user
        object_key = evidence_object_key(makerspace.id, data["evidence_type"])
        try:
            upload = presigned_upload(object_key, data["content_type"])
        except StorageUnavailable:
            return storage_unavailable_response()
        with transaction.atomic():
            if returning:
                makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
                if not feature_enabled(makerspace, "inventory.self_checkout") and not (
                    has_outstanding_public_loan(makerspace, actor)
                ):
                    require_feature(makerspace, "inventory.self_checkout")
            else:
                makerspace = require_feature_locked(makerspace, "inventory.self_checkout", no_key=True)
            current_user = (
                require_return_standing(actor) if returning else require_borrowing_standing(actor)
            )
            if not is_servable(makerspace):
                raise ValidationError({"makerspace": "Makerspace is not available."})
            recheck_policy(makerspace, principal, current_user=current_user, returning=returning)
            photo = EvidencePhoto.objects.create(
                makerspace=makerspace,
                evidence_type=data["evidence_type"],
                object_key=object_key,
                content_type=data["content_type"],
                size_bytes=data.get("size_bytes"),
                uploaded_by=actor,
            )
            audit.record(
                actor,
                "evidence.upload_url_issued",
                makerspace=makerspace,
                target=photo,
                meta={"surface": "public_self_checkout", "type": data["evidence_type"]},
            )
        response = {
            "evidence_id": photo.pk,
            "upload_url": upload["url"],
            "fields": upload.get("fields", {}),
            "object_key": object_key,
        }
        if upload.get("method"):
            response["method"] = upload["method"]
            response["headers"] = upload.get("headers", {})
        return Response(EvidenceUrlResponseSerializer(response).data, status=status.HTTP_201_CREATED)


class PublicToolCheckoutView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [MemberPrincipalRateThrottle]
    throttle_scope = "public_tool_checkout"

    @extend_schema(
        tags=["Public requests"],
        summary="Check out a public tool by QR",
        auth=[{"jwtAuth": []}, {}],
        parameters=PUBLIC_API_AUTH_PARAMETERS,
        request=PublicToolCheckoutSerializer,
        responses={201: PublicToolLoanSerializer, **PUBLIC_ERROR_RESPONSES},
        examples=[PUBLIC_TOOL_CHECKOUT_EXAMPLE],
    )
    def post(self, request, makerspace_slug, *args, **kwargs):
        makerspace = get_public_makerspace(makerspace_slug)
        require_feature(makerspace, "inventory.self_checkout")
        checkin_submission = checkin_requests_allowed(makerspace)
        if not checkin_submission:
            if not request.user.is_authenticated:
                raise NotAuthenticated()
            require_active_member_presence(request.user, makerspace)
        serializer = PublicToolCheckoutSerializer(
            data=request.data,
            context={"checkin_submission": checkin_submission},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        principal = resolve_request_principal(
            makerspace,
            request,
            mid=checkin_submit.require_mid(data) if checkin_submission else None,
            typed_name=data.get("name", ""),
            view=self,
        )
        actor = principal.user if principal is not None else request.user
        loan = self_checkout_workflow.checkout_tool(
            makerspace,
            actor,
            data.get("payload"),
            qr_payloads=data.get("qr_payloads"),
            evidence_id=data["evidence_id"],
            remark=data.get("remark", ""),
            principal=principal,
        )
        return Response(PublicToolLoanSerializer(loan).data, status=status.HTTP_201_CREATED)


class PublicToolReturnAccessView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [MemberPrincipalRateThrottle]
    throttle_scope = "public_read"

    @extend_schema(
        tags=["Public requests"],
        summary="Check access to return an outstanding public tool loan",
        parameters=PUBLIC_API_AUTH_PARAMETERS,
        responses={200: PublicToolReturnAccessSerializer, **PUBLIC_ERROR_RESPONSES},
    )
    def get(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        user = request.user
        active = eligible = False
        try:
            require_active_member_presence(user, makerspace, allow_restricted=True)
        except PresenceRequired:
            eligible = True
        except (MemberPresenceRequired, WaiverAcceptanceRequired):
            pass
        else:
            active = eligible = True
        result = PublicToolReturnAccessSerializer({
            "active": active,
            "can_return_tools": eligible and has_outstanding_public_loan(makerspace, user),
        })
        return Response(result.data, headers={"Cache-Control": "private, no-store"})


class PublicToolReturnView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [MemberPrincipalRateThrottle]
    throttle_scope = "public_tool_return"

    @extend_schema(
        tags=["Public requests"],
        summary="Return a public tool by QR",
        auth=[{"jwtAuth": []}, {}],
        parameters=PUBLIC_API_AUTH_PARAMETERS,
        request=PublicToolScanSerializer,
        responses={200: PublicToolLoanSerializer, **PUBLIC_ERROR_RESPONSES},
        examples=[PUBLIC_TOOL_SCAN_EXAMPLE],
    )
    def post(self, request, makerspace_slug, *args, **kwargs):
        makerspace = get_public_makerspace(makerspace_slug)
        checkin_submission = checkin_requests_allowed(makerspace)
        # `allow_restricted`: restriction stops new borrowing, not giving hardware back,
        # so a RESTRICTED (never suspended) borrower may return their own loan here.
        # Evidence, remark, ownership and audit are enforced by `return_tool` exactly
        # as for anyone else.
        if not checkin_submission:
            if not request.user.is_authenticated:
                raise NotAuthenticated()
            require_active_member_presence(request.user, makerspace, allow_restricted=True)
        serializer = PublicToolScanSerializer(
            data=request.data,
            context={"checkin_submission": checkin_submission},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        principal = resolve_request_principal(
            makerspace,
            request,
            mid=checkin_submit.require_mid(data) if checkin_submission else None,
            typed_name=data.get("name", ""),
            view=self,
            throttles=(CheckinMidReturnThrottle,),
            allow_restricted=True,
        )
        actor = principal.user if principal is not None else request.user
        loan = self_checkout_workflow.return_tool(
            makerspace,
            actor,
            data["payload"],
            evidence_id=data["evidence_id"],
            remark=data["remark"],
            report_problem=data["report_problem"],
            problem_note=data["problem_note"],
            principal=principal,
        )
        return Response(PublicToolLoanSerializer(loan).data)

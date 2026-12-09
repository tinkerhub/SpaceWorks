import uuid
from types import SimpleNamespace

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.apiclients.throttling import ClientTierRateThrottle
from apps.checkin.throttles import CheckinMidUploadThrottle
from apps.machines.models import MachineServiceRequest
from apps.machines.public_printer_service import (
    printer_retry_input,
    public_pools,
    public_queues,
    public_status,
    resolve_queue,
    stage_upload,
    submit_request,
)
from apps.machines.public_printer_service_serializers import (
    PublicPrinterPoolSerializer,
    PublicPrinterQueueSerializer,
    PublicPrinterStatusSerializer,
    PublicPrinterSubmitResponseSerializer,
    PublicPrinterSubmitSerializer,
    PublicPrinterUploadSerializer,
)
from apps.machines.public_service_catalog import resolve_public_service_type
from apps.machines.public_service_checkin import CheckinServiceAdmission
from apps.machines.public_service_serializers import (
    PublicPrinterUploadResponseSerializer,
)
from apps.machines.views_public_service import (
    SERVICE_SUBMIT_ERRORS,
    authorize_public_account,
    require_public_machine_requester,
)
from apps.makerspaces.lookup import get_public_makerspace
from apps.makerspaces.platform import module_enabled
from apps.makerspaces.request_access import checkin_requests_allowed


def _require_printer_module(makerspace):
    """The public printer surface belongs to `printing`, which is separately optional.

    This gated on `machine_service` instead, so the RECOMMENDED profile -- which ships
    `machine_service` ON and `printing` OFF -- exposed the entire public printer API for a
    module the operator had explicitly left off. `printing` already declares
    `requires_modules=("machine_service",)`, so the dependency runs the other way and
    checking `printing` alone is both necessary and sufficient.
    """
    if not module_enabled(makerspace, "printing"):
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"module": "printing is disabled for this makerspace."})


class PublicPrinterQueuesView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = "public_read"

    @extend_schema(tags=["Public machine service"], auth=[], responses={200: PublicPrinterQueueSerializer(many=True)})
    def get(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        _require_printer_module(makerspace)
        return Response(PublicPrinterQueueSerializer(public_queues(makerspace), many=True).data)


class PublicPrinterPoolsView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = "public_read"

    @extend_schema(tags=["Public machine service"], auth=[], responses={200: PublicPrinterPoolSerializer(many=True)})
    def get(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        _require_printer_module(makerspace)
        return Response(PublicPrinterPoolSerializer(public_pools(makerspace), many=True).data)


class PublicPrinterUploadView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = "print_request_submit"

    @extend_schema(
        tags=["Public machine service"],
        auth=[{"jwtAuth": []}, {}],
        request=PublicPrinterUploadSerializer,
        responses={
            201: PublicPrinterUploadResponseSerializer,
            **SERVICE_SUBMIT_ERRORS,
        },
    )
    def post(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        _require_printer_module(makerspace)
        checkin_submission = checkin_requests_allowed(makerspace)
        if not checkin_submission:
            if not request.user.is_authenticated:
                raise NotAuthenticated()
            require_public_machine_requester(request.user, makerspace)
        serializer = PublicPrinterUploadSerializer(
            data=request.data,
            context={"checkin_submission": checkin_submission},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        actor, authorize = request.user, authorize_public_account
        if checkin_submission:
            admission = CheckinServiceAdmission(makerspace, request.user, data)
            queue = resolve_queue(makerspace, data.get("queue_id"))
            resolve_public_service_type(makerspace, queue.machine_type_id)
            actor, authorize = admission.verify(request, self, throttles=(CheckinMidUploadThrottle,))
        return Response(
            stage_upload(makerspace, data, actor, authorize=authorize),
            status=status.HTTP_201_CREATED,
        )


class PublicPrinterRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = "print_request_submit"

    @extend_schema(
        tags=["Public machine service"],
        description="Submit a public print job. A matching check-in retry with the same idempotency_key "
        "returns the existing job without another roster fetch.",
        auth=[{"jwtAuth": []}, {}],
        request=PublicPrinterSubmitSerializer,
        responses={
            201: PublicPrinterSubmitResponseSerializer,
            **SERVICE_SUBMIT_ERRORS,
        },
    )
    def post(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        _require_printer_module(makerspace)
        checkin_submission = checkin_requests_allowed(makerspace)
        if not checkin_submission and not request.user.is_authenticated:
            raise NotAuthenticated()
        if str(request.data.get("website", "")).strip():
            decoy = SimpleNamespace(public_token=uuid.uuid4(), status=MachineServiceRequest.Status.PENDING)
            return Response(PublicPrinterSubmitResponseSerializer(decoy).data, status=status.HTTP_201_CREATED)
        if not checkin_submission:
            require_public_machine_requester(request.user, makerspace)
        serializer = PublicPrinterSubmitSerializer(
            data=request.data,
            context={"checkin_submission": checkin_submission},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        actor, authorize, retry = request.user, authorize_public_account, None
        if checkin_submission:
            admission = CheckinServiceAdmission(makerspace, request.user, data)
            retry = admission.retry(printer_retry_input(data))
            if retry is not None and (existing := retry.find()) is not None:
                return Response(
                    PublicPrinterSubmitResponseSerializer(existing).data, status=status.HTTP_201_CREATED,
                )
            queue = resolve_queue(makerspace, data.get("queue_id"))
            resolve_public_service_type(makerspace, queue.machine_type_id)
            actor, authorize = admission.verify(request, self)
        row = submit_request(makerspace, data, actor, retry=retry, authorize=authorize)
        return Response(PublicPrinterSubmitResponseSerializer(row).data, status=status.HTTP_201_CREATED)


class PublicPrinterStatusView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ClientTierRateThrottle]
    throttle_scope = "request_status"

    @extend_schema(tags=["Public machine service"], auth=[], responses={200: PublicPrinterStatusSerializer})
    def get(self, request, public_token):
        row, counts = public_status(public_token)
        return Response(PublicPrinterStatusSerializer(row, context={"queue_counts": counts}).data)

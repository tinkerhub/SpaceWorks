import uuid
from types import SimpleNamespace

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.apiclients.throttling import MachineServiceSubmissionThrottle
from apps.checkin.errors import denied
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.machines.models import MachineServiceRequest
from apps.machines.printer_capabilities import is_printer_type
from apps.machines.public_service_catalog import resolve_public_service_type
from apps.machines.public_service_checkin import CheckinServiceAdmission
from apps.machines.public_service_intake import submit_typed_request
from apps.machines.public_service_legacy import (
    resolve_public_machine,
    submit_legacy_machine,
)
from apps.machines.public_service_serializers import (
    PRINTER_INPUT_FIELDS,
    PublicMachineServiceEligibilitySerializer,
    PublicMachineServiceSubmitResponseSerializer,
    PublicMachineServiceSubmitSerializer,
)
from apps.makerspaces.guards import require_module
from apps.makerspaces.lookup import get_public_makerspace
from apps.makerspaces.platform import module_enabled
from apps.makerspaces.request_access import checkin_requests_allowed
from apps.openapi import PUBLIC_API_AUTH_PARAMETERS
from apps.presence.guard import require_active_account, require_active_member_presence

SERVICE_SUBMIT_ERRORS = {
    400: OpenApiResponse(ErrorSerializer, description="Invalid machine service request input."),
    401: OpenApiResponse(ErrorSerializer, description="Authentication is required."),
    403: OpenApiResponse(ErrorSerializer, description="Active membership, waiver acceptance, and presence are required."),
    404: OpenApiResponse(ErrorSerializer, description="Makerspace, published machine type or machine not found."),
    409: OpenApiResponse(ErrorSerializer, description="Machine service request conflict, including reuse of an idempotency key with different input."),
    429: OpenApiResponse(ErrorSerializer, description="Request rate limit exceeded."),
    503: OpenApiResponse(ErrorSerializer, description="Check-in roster, storage or protected writes are temporarily unavailable."),
}


def require_public_machine_requester(user, makerspace):
    """Same identity contract as the public BORROW request, for the same reason.

    A machine-service or print request is a PROPOSAL that staff act on -- the requester is
    asking for a job to be run, not operating the machine themselves -- so it must not
    hard-require a MakerspaceMembership row. Doing so made the surface dead for every
    ordinary account on the default `recommended` profile, which ships `machine_service`
    with `membership` off.

    Mirrors `apps/hardware_requests/public_views.py`: membership, waiver and presence when
    the community module is installed; an active account when it is not, because waiver
    acceptance lives on MakerspaceMembership and cannot be recorded at all without it.
    """
    if module_enabled(makerspace, "membership"):
        return require_active_member_presence(user, makerspace)
    return require_active_account(user, makerspace)


def authorize_public_account(makerspace, user):
    if checkin_requests_allowed(makerspace):
        raise denied("not_checked_in", "Check-in settings changed. Reload the page and try again.")
    require_public_machine_requester(user, makerspace)


class PublicMachineServiceEligibilityView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_read"

    @extend_schema(
        tags=["Public machine service"], summary="Check account eligibility to submit a public machine service request",
        request=None, parameters=PUBLIC_API_AUTH_PARAMETERS,
        responses={200: PublicMachineServiceEligibilitySerializer, **SERVICE_SUBMIT_ERRORS},
    )
    def get(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        require_module(makerspace, "machine_service")
        authorize_public_account(makerspace, request.user)
        return Response({"eligible": True}, headers={"Cache-Control": "private, no-store"})


class PublicMachineServiceSubmitView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [MachineServiceSubmissionThrottle]
    throttle_scope = "public_request_submit"

    @extend_schema(
        tags=["Public machine service"],
        summary="Submit a public machine service request",
        description="Choose machine_type_id for an unassigned queued proposal; staff assign the machine later. "
        "Supply exactly one of machine_type_id or the legacy machine_id. Printer fields are accepted only for printer types. "
        "Requires an active requester or a verified checked-in principal. A matching check-in retry with the same "
        "idempotency_key returns the existing job without another roster fetch.",
        parameters=[*PUBLIC_API_AUTH_PARAMETERS, OpenApiParameter("eligibility", bool, description="Check account eligibility only. Send an empty body.")],
        auth=[{"jwtAuth": []}, {}],
        request=PublicMachineServiceSubmitSerializer,
        responses={200: OpenApiResponse({"type": "object", "properties": {"eligible": {"type": "boolean"}}}),
                   201: PublicMachineServiceSubmitResponseSerializer, **SERVICE_SUBMIT_ERRORS},
    )
    def post(self, request, makerspace_slug):
        makerspace = get_public_makerspace(makerspace_slug)
        require_module(makerspace, "machine_service")
        checkin_submission = checkin_requests_allowed(makerspace)
        if not checkin_submission:
            if not request.user.is_authenticated:
                raise NotAuthenticated()
            # main's helper, not require_active_member_presence directly: a service
            # request is a PROPOSAL staff act on, so it must not hard-require a
            # membership row on profiles that ship machine_service with membership off.
            require_public_machine_requester(request.user, makerspace)
        if request.query_params.get("eligibility") == "true":
            if checkin_submission:
                raise denied("not_checked_in", "Check-in settings changed. Reload the page and try again.")
            return Response({"eligible": True}, headers={"Cache-Control": "no-store"})
        if _honeypot_filled(request.data):
            decoy = SimpleNamespace(
                public_token=uuid.uuid4(), status=MachineServiceRequest.Status.PENDING,
            )
            return Response(
                PublicMachineServiceSubmitResponseSerializer(decoy).data,
                status=status.HTTP_201_CREATED,
            )
        serializer = PublicMachineServiceSubmitSerializer(
            data=request.data,
            context={"checkin_submission": checkin_submission},
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        supplied_printer_fields = PRINTER_INPUT_FIELDS.intersection(request.data)
        admission = CheckinServiceAdmission(makerspace, request.user, data) if checkin_submission else None
        retry = admission.retry({**data, "supplied_printer_fields": sorted(supplied_printer_fields)}) if admission else None
        if retry is not None and (existing := retry.find()) is not None:
            return Response(
                PublicMachineServiceSubmitResponseSerializer(existing).data,
                status=status.HTTP_201_CREATED,
            )
        if "machine_type_id" in data:
            machine_type = resolve_public_service_type(makerspace, data["machine_type_id"])
            if not is_printer_type(machine_type) and supplied_printer_fields:
                raise ValidationError("Printer fields require a printer machine type.")
        else:
            resolve_public_machine(makerspace, data["machine_id"])
        actor, authorize = admission.verify(request, self) if admission else (request.user, authorize_public_account)
        if "machine_type_id" in data:
            service_request = submit_typed_request(
                makerspace, data, actor,
                supplied_printer_fields=supplied_printer_fields,
                retry=retry, authorize=authorize,
            )
        else:
            service_request = submit_legacy_machine(
                makerspace, data["machine_id"], data, actor, retry=retry, authorize=authorize,
            )
        return Response(
            PublicMachineServiceSubmitResponseSerializer(service_request).data,
            status=status.HTTP_201_CREATED,
        )


def _honeypot_filled(payload):
    try:
        value = payload.get("website", "")
    except AttributeError:
        return False
    return bool(str(value).strip())

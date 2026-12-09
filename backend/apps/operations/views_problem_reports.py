from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff, require_action
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.hardware_requests.models import PublicProblemReport
from apps.hardware_requests.problem_report_workflow import triage_problem_report
from apps.hardware_requests.workflow_errors import InvalidTransition
from apps.operations.serializers_problem_reports import (
    OpenProblemReportSerializer,
    ProblemReportTriageResponseSerializer,
    ProblemReportTriageSerializer,
)
from apps.operations.views_report_helpers import _makerspace_for_inventory_view


_ACCESS_RESPONSES = {
    403: OpenApiResponse(description="Active staff with edit inventory permission required."),
    404: OpenApiResponse(description="Makerspace or report outside the accessible inventory scope."),
}


def _editable_reports(request, makerspace_id):
    makerspace = _makerspace_for_inventory_view(
        request.user, makerspace_id, report_action=rbac.Action.EDIT_INVENTORY,
    )
    require_action(request.user, rbac.Action.EDIT_INVENTORY, makerspace.id)
    return PublicProblemReport.objects.filter(
        makerspace_id=makerspace.id, request__makerspace_id=makerspace.id,
        loan__makerspace_id=makerspace.id,
    )


class OpenProblemReportListView(generics.ListAPIView):
    permission_classes = [IsActiveStaff]
    serializer_class = OpenProblemReportSerializer

    @extend_schema(
        tags=["Admin inventory"],
        summary="List open problem reports for inventory triage",
        responses={200: OpenProblemReportSerializer(many=True), **_ACCESS_RESPONSES},
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return (
            _editable_reports(self.request, self.kwargs["makerspace_id"])
            .filter(resolved_at__isnull=True)
            .select_related("requester", "loan", "request")
            .prefetch_related("request__items__product")
            .order_by("created_at", "pk")
        )


class ProblemReportResolveView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Admin inventory"],
        summary="Resolve a public problem report",
        description=(
            "Legacy shortcut for triage with outcome no_issue: quarantined units "
            "return to available stock and the report is closed. Idempotent."
        ),
        request=None,
        responses={200: OpenApiTypes.OBJECT, 400: ErrorSerializer, **_ACCESS_RESPONSES},
    )
    def post(self, request, makerspace_id, pk, *args, **kwargs):
        reports = _editable_reports(request, makerspace_id)
        report = get_object_or_404(reports, pk=pk)
        if report.resolved_at is None:
            # Resolving is triage with outcome no_issue: it releases any units the
            # report quarantined back to available. Stamping resolved_at directly left
            # them stranded on the needs-fix shelf, with triage refusing forever after.
            try:
                triage_problem_report(
                    report,
                    request.user,
                    outcome=PublicProblemReport.Outcome.NO_ISSUE,
                    resolutions=[],
                    note="Resolved without triage findings.",
                )
            except InvalidTransition:
                if not reports.filter(pk=pk, resolved_at__isnull=False).exists():
                    raise
        return Response({"id": report.id, "resolved": True})


class ProblemReportTriageView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = ProblemReportTriageSerializer

    @extend_schema(
        tags=["Admin inventory"],
        summary="Triage a public problem report",
        request=ProblemReportTriageSerializer,
        responses={
            200: ProblemReportTriageResponseSerializer, 400: ErrorSerializer,
            409: OpenApiResponse(ErrorSerializer, description="The report is already triaged."),
            **_ACCESS_RESPONSES,
        },
    )
    def post(self, request, makerspace_id, pk, *args, **kwargs):
        report = get_object_or_404(_editable_reports(request, makerspace_id), pk=pk)
        serializer = ProblemReportTriageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        resolved = triage_problem_report(
            report, request.user, **serializer.validated_data
        )
        return Response(
            {
                "id": resolved.id,
                "outcome": resolved.outcome,
                "resolved": resolved.resolved_at is not None,
            }
        )

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff, require_action
from apps.hardware_requests.models import PublicProblemReport
from apps.hardware_requests.problem_report_workflow import triage_problem_report
from apps.makerspaces.guards import require_module
from apps.operations.serializers_problem_reports import (
    ProblemReportTriageResponseSerializer,
    ProblemReportTriageSerializer,
)
from apps.operations.views_reports import _makerspace_for_inventory_view


class ProblemReportResolveView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Analytics"],
        summary="Resolve a public problem report",
        description=(
            "Legacy shortcut for triage with outcome no_issue: quarantined units "
            "return to available stock and the report is closed. Idempotent."
        ),
        request=None,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request, makerspace_id, pk, *args, **kwargs):
        makerspace = _makerspace_for_inventory_view(request.user, makerspace_id)
        require_action(request.user, rbac.Action.EDIT_INVENTORY, makerspace.id)
        require_module(makerspace, "reports")
        report = get_object_or_404(
            PublicProblemReport.objects.filter(makerspace_id=makerspace.id), pk=pk
        )
        if report.resolved_at is None:
            # Resolving is triage with outcome no_issue: it releases any units the
            # report quarantined back to available. Stamping resolved_at directly left
            # them stranded on the needs-fix shelf, with triage refusing forever after.
            triage_problem_report(
                report,
                request.user,
                outcome=PublicProblemReport.Outcome.NO_ISSUE,
                resolutions=[],
                note="Resolved without triage findings.",
            )
        return Response({"id": report.id, "resolved": True})


class ProblemReportTriageView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = ProblemReportTriageSerializer

    @extend_schema(
        tags=["Analytics"],
        summary="Triage a public problem report",
        request=ProblemReportTriageSerializer,
        responses={200: ProblemReportTriageResponseSerializer},
    )
    def post(self, request, makerspace_id, pk, *args, **kwargs):
        makerspace = _makerspace_for_inventory_view(request.user, makerspace_id)
        require_action(request.user, rbac.Action.EDIT_INVENTORY, makerspace.id)
        require_module(makerspace, "reports")
        report = get_object_or_404(
            PublicProblemReport.objects.filter(makerspace_id=makerspace.id), pk=pk
        )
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
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import rbac
from apps.admin_api.permissions import IsActiveStaff, require_action
from apps.makerspaces.guards import require_module
from apps.makerspaces.origin_scope import NO_STAFF_ORIGIN_SCOPE, staff_origin_scope
from apps.operations.report_applicability import applicable_fields, report_applicable, require_report_applicable
from apps.operations.report_scope import eligible_makerspaces
from apps.operations import accountability, reports
from apps.operations.serializers_accountability import AccountabilityReportSerializer
from apps.operations.org_report_strategies import STRATEGIES
from apps.operations.report_registry import REPORT_DEFINITIONS
from apps.operations.report_exports import _csv_response, _xlsx_cell, _xlsx_response
from apps.operations.schemas_reports import ANALYTICS_REPORT_RESPONSE
from apps.operations.serializers import EmptySerializer, GenericObjectSerializer
from apps.operations.serializers_reports import ReportErrorSerializer
from apps.operations.serializers_report_catalog import ReportCatalogSerializer
from apps.operations.serializers_reports_payments import PaymentReportFilterSerializer
from apps.payments.models import Payment
from apps.operations.views_report_helpers import (
    _date_range,
    _limit_param,
    _makerspace_for_catalog,
    _makerspace_for_inventory_view,
    _page_params,
    _require_superadmin,
)


DATE_RANGE_PARAMETERS = [
    OpenApiParameter("start", OpenApiTypes.DATE, OpenApiParameter.QUERY),
    OpenApiParameter("end", OpenApiTypes.DATE, OpenApiParameter.QUERY),
]
PAYMENT_FILTER_PARAMETERS = [
    OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=Payment.Status.values),
    OpenApiParameter("subject_type", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=Payment.SubjectType.values),
]
PREVIEW_PARAMETERS = [
    OpenApiParameter("limit", OpenApiTypes.INT, OpenApiParameter.QUERY),
    *DATE_RANGE_PARAMETERS,
    *PAYMENT_FILTER_PARAMETERS,
    OpenApiParameter("grain", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["day", "month"]),
]
ERROR_RESPONSES = {
    400: OpenApiResponse(ReportErrorSerializer, description="Invalid report request."),
    401: OpenApiResponse(ReportErrorSerializer, description="Authentication required."),
    403: OpenApiResponse(ReportErrorSerializer, description="Permission denied."),
    404: OpenApiResponse(ReportErrorSerializer, description="Makerspace or report not found."),
}
EXPORT_RESPONSES = {
    (200, "text/csv"): OpenApiTypes.STR,
    (200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): OpenApiTypes.BINARY,
    **ERROR_RESPONSES,
}


class AnalyticsView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = GenericObjectSerializer

    @extend_schema(
        tags=["Analytics"], summary="Get analytics report", request=None,
        parameters=PREVIEW_PARAMETERS,
        responses={200: ANALYTICS_REPORT_RESPONSE, **ERROR_RESPONSES},
    )
    def get(self, request, makerspace_id, report_key="summary", *args, **kwargs):
        # Resolved by VIEW_INVENTORY OR the report's own action: inventory viewers keep the
        # 403 pinned by test_report_rbac_status_codes_match_inventory_first_resolution,
        # and a role the catalog lists the report for (view_audit only) is not a 404.
        definition = reports.validate_report_key(report_key)
        makerspace = _makerspace_for_inventory_view(
            request.user, makerspace_id, definition.required_action
        )
        require_action(request.user, definition.required_action, makerspace.id)
        require_module(makerspace, "reports")
        require_report_applicable(definition, makerspace)
        return Response(reports.report_data(
            report_key, makerspace.id,
            limit=_limit_param(request), date_range=_date_range(request),
            report_filters=_report_filters(request, report_key), grain=_grain_param(request, definition),
        ))


class ReportCatalogView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = ReportCatalogSerializer

    @extend_schema(
        tags=["Reports"], summary="List makerspace report catalog", request=None,
        responses={200: ReportCatalogSerializer, **ERROR_RESPONSES},
    )
    def get(self, request, makerspace_id, *args, **kwargs):
        makerspace = _makerspace_for_catalog(request.user, makerspace_id)
        require_module(makerspace, "reports")
        # Off means absent: a report whose modules are switched off is omitted, not listed
        # as unavailable, and a section report lists only the columns it will return.
        entries = [
            _catalog_entry(
                definition, available=True, reason=None,
                fields=applicable_fields(definition, makerspace),
            )
            for definition in REPORT_DEFINITIONS
            if rbac.can(request.user, definition.required_action, makerspace.id)
            and report_applicable(definition, makerspace)
        ]
        return Response({"results": entries})


class AggregateReportCatalogView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = ReportCatalogSerializer

    @extend_schema(
        tags=["Reports"], summary="List deployment report catalog", request=None,
        responses={200: ReportCatalogSerializer, **ERROR_RESPONSES},
    )
    def get(self, request, *args, **kwargs):
        _require_superadmin(request.user)
        # A deployment-wide report is listed when it applies to at least one space it
        # would aggregate; one that no eligible space has switched on is omitted.
        spaces = list(eligible_makerspaces())
        return Response({"results": [
            _catalog_entry(definition, available=None, reason=None)
            for definition in REPORT_DEFINITIONS
            if not spaces or any(report_applicable(definition, space) for space in spaces)
        ]})


class AccountabilityReportView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = AccountabilityReportSerializer

    @extend_schema(
        tags=["Analytics"], summary="Requester accountability dashboard",
        request=None, responses={200: AccountabilityReportSerializer, **ERROR_RESPONSES},
    )
    def get(self, request, makerspace_id, *args, **kwargs):
        makerspace = _makerspace_for_inventory_view(
            request.user, makerspace_id, rbac.Action.VIEW_AUDIT
        )
        require_action(request.user, rbac.Action.VIEW_AUDIT, makerspace.id)
        require_module(makerspace, "reports")
        # Restrict and restore are deployment-wide actions; a tenant-origin
        # session cannot reach their global routes.
        actor = request.user if staff_origin_scope(request) is NO_STAFF_ORIGIN_SCOPE else None
        return Response(accountability.accountability_data(makerspace.id, actor=actor))


class AggregateAnalyticsView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = GenericObjectSerializer

    @extend_schema(
        tags=["Analytics"], summary="Get aggregate analytics report", request=None,
        parameters=[
            OpenApiParameter("report_key", OpenApiTypes.STR, OpenApiParameter.PATH, enum=reports.REPORT_KEYS),
            *PREVIEW_PARAMETERS,
        ],
        responses={200: ANALYTICS_REPORT_RESPONSE, **ERROR_RESPONSES},
    )
    def get(self, request, report_key="summary", *args, **kwargs):
        _require_superadmin(request.user)
        definition = reports.validate_report_key(report_key)
        return Response(reports.report_data(
            report_key, limit=_limit_param(request), date_range=_date_range(request),
            report_filters=_report_filters(request, report_key),
            grain=_grain_param(request, definition),
        ))


class ReportExportView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = EmptySerializer

    @extend_schema(
        tags=["Reports"], summary="Export report", request=None,
        parameters=[
            OpenApiParameter("report_key", OpenApiTypes.STR, OpenApiParameter.PATH, enum=reports.REPORT_KEYS),
            OpenApiParameter("format", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["csv", "xlsx"]),
            *DATE_RANGE_PARAMETERS,
            *PAYMENT_FILTER_PARAMETERS,
            OpenApiParameter("grain", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["day", "month"]),
        ],
        responses=EXPORT_RESPONSES,
    )
    def get(self, request, makerspace_id, report_key, *args, **kwargs):
        # Same VIEW_INVENTORY-or-report-action resolution as AnalyticsView. Exportability is
        # checked only after the makerspace resolves, so a hidden or out-of-scope space
        # stays a 404 rather than leaking a 400 for a non-exportable report key.
        definition = reports.validate_report_key(report_key)
        makerspace = _makerspace_for_inventory_view(
            request.user, makerspace_id, definition.required_action
        )
        reports.validate_report_key(report_key, for_export=True)
        require_action(request.user, definition.required_action, makerspace.id)
        require_module(makerspace, "reports")
        require_report_applicable(definition, makerspace)
        fmt = _export_format(request)
        rows = reports.report_rows(
            report_key, makerspace.id, date_range=_date_range(request),
            report_filters=_report_filters(request, report_key),
            grain=_grain_param(request, definition),
        )
        return _xlsx_response(rows, f"{report_key}.xlsx") if fmt == "xlsx" else _csv_response(rows, f"{report_key}.csv")


class AggregateReportExportView(APIView):
    permission_classes = [IsActiveStaff]
    serializer_class = EmptySerializer

    @extend_schema(
        tags=["Reports"], summary="Export aggregate report", request=None,
        parameters=[
            OpenApiParameter("report_key", OpenApiTypes.STR, OpenApiParameter.PATH, enum=reports.REPORT_KEYS),
            OpenApiParameter("format", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["csv", "xlsx"]),
            *DATE_RANGE_PARAMETERS,
            *PAYMENT_FILTER_PARAMETERS,
            OpenApiParameter("grain", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["day", "month"]),
        ],
        responses=EXPORT_RESPONSES,
    )
    def get(self, request, report_key, *args, **kwargs):
        _require_superadmin(request.user)
        definition = reports.validate_report_key(report_key, for_export=True)
        fmt = _export_format(request)
        rows = reports.report_rows(
            report_key, date_range=_date_range(request),
            report_filters=_report_filters(request, report_key),
            grain=_grain_param(request, definition),
        )
        return _xlsx_response(rows, f"{report_key}.xlsx") if fmt == "xlsx" else _csv_response(rows, f"{report_key}.csv")


def report_data(makerspace_id, report_key):
    return reports.report_data(report_key, makerspace_id)


def report_rows(makerspace_id, report_key):
    return reports.report_rows(report_key, makerspace_id)


def _export_format(request):
    fmt = (request.query_params.get("format") or "csv").strip().lower()
    if fmt not in {"csv", "xlsx"}:
        raise ValidationError({"format": "Use csv or xlsx."})
    return fmt


def _report_filters(request, report_key):
    if report_key == "procurement-performance":
        return {"actor": request.user}
    if report_key != "payment-reconciliation":
        return {}
    serializer = PaymentReportFilterSerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _grain_param(request, definition):
    value = (request.query_params.get("grain") or "day").strip().lower()
    allowed = definition.grains or ("day",)
    if value not in allowed:
        raise ValidationError({"grain": f"Use one of: {', '.join(allowed)}."})
    return value


def _catalog_entry(definition, *, available, reason, fields=None):
    return {
        "key": definition.key, "title": definition.title or definition.key.replace("-", " ").title(),
        "fields": list(definition.fields) if fields is None else fields, "exportable": definition.exportable,
        "summary": definition.summary, "required_modules": list(definition.required_modules),
        "available": available, "unavailable_reason": reason,
        "grains": list(definition.grains or ("day",)), "chart_hint": definition.chart_hint,
        "aggregate_supported": definition.key in STRATEGIES,
    }

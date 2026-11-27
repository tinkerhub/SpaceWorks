from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from django.shortcuts import get_object_or_404
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.admin_api.permissions import IsActiveStaff
from apps.accounts import rbac
from apps.hardware_requests.exceptions import ErrorSerializer
from apps.payments.models import Payment
from apps.payments.reconciliation import list_payments, reconcile_payments
from apps.payments.refunds import mark_refunded
from apps.payments.serializers_reconciliation import (
    PaymentBulkActionSerializer,
    PaymentListFilterSerializer,
    PaymentReconciliationPageSerializer,
    PaymentReconciliationSerializer,
)
from apps.makerspaces.guards import require_module
from apps.makerspaces.servability import servable_queryset
from apps.payments.subjects import resolve_subject_labels

ERRORS = {
    400: OpenApiResponse(ErrorSerializer, description="Invalid payment request."),
    403: OpenApiResponse(ErrorSerializer, description="Permission denied."),
    404: OpenApiResponse(ErrorSerializer, description="Payment or makerspace not found."),
    409: OpenApiResponse(ErrorSerializer, description="Payment is already terminal."),
}


class _PaymentPagination(PageNumberPagination):
    page_size = 24


def _reconcilable_makerspace(actor, makerspace_id):
    return get_object_or_404(
        rbac.scope_by_action(
            actor, rbac.Action.MANAGE_MAKERSPACE, servable_queryset(), field="id",
        ),
        pk=makerspace_id,
    )


class PaymentListView(APIView):
    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Payments"],
        summary="List makerspace payments for reconciliation",
        request=None,
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR, enum=Payment.Status.values),
            OpenApiParameter("subject_type", OpenApiTypes.STR, enum=Payment.SubjectType.values),
            OpenApiParameter("refund_owed", OpenApiTypes.BOOL),
            OpenApiParameter("page", OpenApiTypes.INT),
        ],
        responses={200: PaymentReconciliationPageSerializer, **ERRORS},
    )
    def get(self, request, makerspace_id):
        _reconcilable_makerspace(request.user, makerspace_id)
        filters = PaymentListFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        queryset = list_payments(
            actor=request.user,
            makerspace_id=makerspace_id,
            **filters.validated_data,
        )
        paginator = _PaymentPagination()
        rows = list(paginator.paginate_queryset(queryset, request, view=self))
        context = {"payment_subject_labels": resolve_subject_labels(rows)}
        return paginator.get_paginated_response(
            PaymentReconciliationSerializer(rows, many=True, context=context).data
        )


class _PaymentActionView(APIView):
    permission_classes = [IsActiveStaff]
    target_status = None

    def post(self, request, makerspace_id, payment_id):
        payment = reconcile_payments(
            actor=request.user,
            makerspace_id=makerspace_id,
            payment_ids=[payment_id],
            target_status=self.target_status,
        )[0]
        context = {
            "payment_subject_labels": resolve_subject_labels([payment])
        }
        return Response(PaymentReconciliationSerializer(payment, context=context).data)


class PaymentMarkOfflineView(_PaymentActionView):
    target_status = Payment.Status.PAID_OFFLINE

    @extend_schema(
        tags=["Payments"], summary="Mark a payment paid offline", request=None,
        responses={200: PaymentReconciliationSerializer, **ERRORS},
    )
    def post(self, request, makerspace_id, payment_id):
        return super().post(request, makerspace_id, payment_id)


class PaymentWaiveView(_PaymentActionView):
    target_status = Payment.Status.WAIVED

    @extend_schema(
        tags=["Payments"], summary="Waive a payment", request=None,
        responses={200: PaymentReconciliationSerializer, **ERRORS},
    )
    def post(self, request, makerspace_id, payment_id):
        return super().post(request, makerspace_id, payment_id)


class _PaymentBulkActionView(APIView):
    permission_classes = [IsActiveStaff]
    target_status = None

    def post(self, request, makerspace_id):
        payload = PaymentBulkActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        payments = reconcile_payments(
            actor=request.user,
            makerspace_id=makerspace_id,
            payment_ids=payload.validated_data["ids"],
            target_status=self.target_status,
        )
        context = {
            "payment_subject_labels": resolve_subject_labels(payments)
        }
        return Response(
            PaymentReconciliationSerializer(payments, many=True, context=context).data
        )


class PaymentBulkMarkOfflineView(_PaymentBulkActionView):
    target_status = Payment.Status.PAID_OFFLINE

    @extend_schema(
        tags=["Payments"], summary="Mark payments paid offline in one transaction",
        request=PaymentBulkActionSerializer,
        responses={200: PaymentReconciliationSerializer(many=True), **ERRORS},
    )
    def post(self, request, makerspace_id):
        return super().post(request, makerspace_id)


class PaymentBulkWaiveView(_PaymentBulkActionView):
    target_status = Payment.Status.WAIVED

    @extend_schema(
        tags=["Payments"], summary="Waive payments in one transaction",
        request=PaymentBulkActionSerializer,
        responses={200: PaymentReconciliationSerializer(many=True), **ERRORS},
    )
    def post(self, request, makerspace_id):
        return super().post(request, makerspace_id)


class PaymentMarkRefundedView(APIView):
    """Record that a refund owed on a cancelled booking/registration was paid back.

    Bookkeeping only -- no gateway call. Same subject authority as mark-offline/waive.
    Gated on the `payments` module: refund-owed rows only arise from paid booking/event
    charges, and with payments off this surface (like the console panel) is absent.
    """

    permission_classes = [IsActiveStaff]

    @extend_schema(
        tags=["Payments"], summary="Mark an owed refund as paid back", request=None,
        responses={200: PaymentReconciliationSerializer, **ERRORS},
    )
    def post(self, request, makerspace_id, payment_id):
        require_module(_reconcilable_makerspace(request.user, makerspace_id), "payments")
        payment = mark_refunded(
            actor=request.user, makerspace_id=makerspace_id, payment_id=payment_id,
        )
        context = {"payment_subject_labels": resolve_subject_labels([payment])}
        return Response(PaymentReconciliationSerializer(payment, context=context).data)

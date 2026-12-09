from django.db.models import (
    Avg, Case, Count, DecimalField, DurationField, ExpressionWrapper, F, IntegerField,
    Max, Q, Sum, Value, When,
)

from apps.operations.report_scope import scoped_ids
from apps.operations.report_types import ReportResult
from apps.operations.reports_common import apply_range, limited, period_expression
from apps.procurement import access
from apps.procurement.models import ToBuyItem
from apps.procurement.receipt_replay import annotate_inventory_receipts


FIELDS = (
    "period", "kind", "status", "items", "units", "received_units", "estimated_total", "actual_total",
    "received_items", "inventoried_items", "average_order_hours", "average_receive_hours",
    "last_activity_at",
)


def build_procurement_performance(makerspace_id, *, limit=None, date_range=None, grain="day", actor=None):
    aggregate = makerspace_id is None
    group = ["period", "kind", "status"]
    if aggregate:
        group.insert(0, "makerspace_id")
    items = ToBuyItem.objects.filter(makerspace_id__in=scoped_ids(makerspace_id, "procurement"))
    if not aggregate and actor is not None:
        items = access.scope_items(items, actor, makerspace_id)
    qs = annotate_inventory_receipts(apply_range(items, "created_at", date_range)).annotate(
        period=period_expression("created_at", grain),
        estimated_line=F("estimated_unit_cost") * F("quantity"),
        posted_units=Case(
            When(kind=ToBuyItem.Kind.HARDWARE, then=F("posted_received_quantity")),
            When(kind=ToBuyItem.Kind.PRINTING, status=ToBuyItem.Status.RECEIVED, then=F("quantity")),
            default=Value(0),
            output_field=IntegerField(),
        ),
        actual_line=Case(
            When(
                kind=ToBuyItem.Kind.HARDWARE, posted_received_quantity__gt=0,
                then=F("actual_unit_cost") * F("posted_received_quantity"),
            ),
            When(
                kind=ToBuyItem.Kind.PRINTING, status=ToBuyItem.Status.RECEIVED,
                then=F("actual_unit_cost") * F("quantity"),
            ),
            output_field=DecimalField(max_digits=20, decimal_places=2),
        ),
        order_duration=ExpressionWrapper(F("ordered_at") - F("created_at"), output_field=DurationField()),
        receive_duration=ExpressionWrapper(F("received_at") - F("ordered_at"), output_field=DurationField()),
    ).values(*group).annotate(
        items=Count("id"), units=Sum("quantity"), received_units=Sum("posted_units"),
        estimated_total=Sum("estimated_line"),
        actual_total=Sum("actual_line"), received_items=Count("id", filter=Q(received_at__isnull=False)),
        inventoried_items=Count("id", filter=Q(moved_to_inventory_at__isnull=False, posted_outstanding_quantity=0)),
        average_order=Avg("order_duration"), average_receive=Avg("receive_duration"),
        last_activity_at=Max("updated_at"),
    ).order_by(*group)
    records = []
    for row in qs:
        row["average_order_hours"] = _hours(row.pop("average_order"))
        row["average_receive_hours"] = _hours(row.pop("average_receive"))
        records.append(row)
    fields = (("makerspace_id",) + FIELDS) if aggregate else FIELDS
    return ReportResult(fields, limited(records, limit))


def _hours(value):
    return round(value.total_seconds() / 3600, 2) if value else None

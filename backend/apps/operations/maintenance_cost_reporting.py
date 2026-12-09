from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, Sum

from apps.operations.reports_common import apply_range


def maintenance_cost_summary(makerspace_ids, date_range):
    from apps.maintenance.models import MaintenanceLog

    logs = apply_range(
        MaintenanceLog.objects.filter(machine__makerspace_id__in=makerspace_ids, cost__isnull=False),
        "performed_at",
        date_range,
    )
    rows = logs.order_by("cost_currency").values("cost_currency").annotate(
        log_count=Count("pk"), total_cost=Sum("cost"),
    )
    totals = []
    unknown_count = 0
    for row in rows:
        if not row["cost_currency"]:
            unknown_count = row["log_count"]
            continue
        amount = row["total_cost"].quantize(Decimal("0.01"))
        average = (amount / row["log_count"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        totals.append({
            "currency": row["cost_currency"], "log_count": row["log_count"],
            "total_cost": str(amount), "average_cost": str(average),
        })
    return totals, unknown_count

"""Select recent hardware requests from an already scoped queryset."""

from itertools import groupby
from operator import attrgetter

from django.db.models import Count, F, QuerySet, Window
from django.db.models.functions import RowNumber

from apps.hardware_requests.models import HardwareRequest

STATUS_ORDER = (
    HardwareRequest.Status.PENDING_APPROVAL,
    HardwareRequest.Status.ACCEPTED,
    HardwareRequest.Status.ISSUED,
    HardwareRequest.Status.PARTIALLY_RETURNED,
    HardwareRequest.Status.RETURNED,
    HardwareRequest.Status.CLOSED_WITH_ISSUE,
    HardwareRequest.Status.REJECTED,
    HardwareRequest.Status.CANCELLED,
)


def recent_by_status(
    queryset: QuerySet[HardwareRequest], *, per_status=3, with_counts=False
) -> list[dict]:
    partition = [F("status")]
    requests = queryset.filter(status__in=STATUS_ORDER).alias(
        status_row=Window(
            RowNumber(),
            partition_by=partition,
            order_by=[F("created_at").desc(), F("id").desc()],
        ),
    )
    if with_counts:
        # The count window sees the entire partition before filtering by row number.
        requests = requests.annotate(
            status_count=Window(Count("pk"), partition_by=partition)
        )
    requests = (
        requests.filter(status_row__lte=per_status)
        .order_by("status", "-created_at", "-id")
        .prefetch_related("items__product")
    )

    groups = {}
    for status, rows in groupby(requests, key=attrgetter("status")):
        results = list(rows)
        group = {"status": status, "results": results}
        if with_counts:
            group["count"] = results[0].status_count
        groups[status] = group
    return [groups[status] for status in STATUS_ORDER if status in groups]

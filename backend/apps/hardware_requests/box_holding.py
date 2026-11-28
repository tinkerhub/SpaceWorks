"""One request per box: which open request holds a container.

A request holds its assigned box from assignment until it is returned, closed or
cancelled (cancellation clears the assignment). `handover_workflow.assign_box` refuses a
box held by another request; the container list reports the holder so the staff picker
can mark it before anyone tries.
"""

from django.db.models import OuterRef, Subquery

from apps.hardware_requests.models import HardwareRequest

BOX_HOLDING_STATUSES = (
    HardwareRequest.Status.ACCEPTED,
    HardwareRequest.Status.ISSUED,
    HardwareRequest.Status.PARTIALLY_RETURNED,
)


def holding_requests(box_ref):
    """Open requests holding `box_ref` (a Box, a pk or an OuterRef), oldest first."""
    return HardwareRequest.objects.filter(
        assigned_box=box_ref, status__in=BOX_HOLDING_STATUSES
    ).order_by("pk")


def with_box_holder(queryset):
    """Annotate boxes with `_held_by_request_id` (the oldest holder) in one query."""
    holder = holding_requests(OuterRef("pk")).values("pk")[:1]
    return queryset.annotate(_held_by_request_id=Subquery(holder))

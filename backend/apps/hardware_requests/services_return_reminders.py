from django.db import transaction
from django.db.models import CharField, F, OuterRef, Subquery
from django.db.models.functions import Cast
from django.utils import timezone

from apps.accounts import rbac
from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.hardware_requests import notifications
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.servability import archived_or_inactive_makerspace_ids
from apps.notifications.emit import emit_notification
from apps.tenant_migration.gate_runtime import fanout_tenant_write

_OPEN = (HardwareRequest.Status.ISSUED, HardwareRequest.Status.PARTIALLY_RETURNED)
_ATTEMPT_ACTION = "request.return_reminder_attempted"


def run_return_reminders(*, now=None, limit=200) -> dict:
    now = now or timezone.now()
    limit = max(int(limit), 1)
    # Only the archived/inactive half: a pending (not-restored) tenant must still
    # reach the not-restored gate so the skip is recorded rather than prefiltered.
    unavailable_makerspace_ids = archived_or_inactive_makerspace_ids()
    excluded_makerspace_ids = (
        unavailable_makerspace_ids | rbac.superadmin_hidden_makerspace_ids()
    )
    last_attempt = AuditLog.objects.filter(
        makerspace_id=OuterRef("makerspace_id"), action=_ATTEMPT_ACTION,
        target_type=HardwareRequest._meta.label_lower,
        target_id=Cast(OuterRef("pk"), CharField()),
    ).order_by("-created_at").values("created_at")[:1]
    queryset = (
        HardwareRequest.objects.select_related("makerspace", "requester")
        .filter(
            status__in=_OPEN,
            return_due_at__lte=now,
            return_reminder_sent_at__isnull=True,
        )
        .exclude(makerspace_id__in=excluded_makerspace_ids)
        .annotate(last_attempt=Subquery(last_attempt))
        .order_by(F("last_attempt").asc(nulls_first=True), "return_due_at", "id")[:limit]
    )
    counts = {"sent": 0, "skipped": 0}
    for hardware_request in queryset:
        with fanout_tenant_write(
            hardware_request.makerspace_id,
            operation="return_reminder",
            counts=counts,
        ) as should_process:
            if not should_process:
                continue
            current = HardwareRequest.objects.filter(
                pk=hardware_request.pk, status__in=_OPEN,
                return_due_at=hardware_request.return_due_at,
            )
            with transaction.atomic():
                claimed = current.filter(return_reminder_sent_at__isnull=True).update(
                    return_reminder_sent_at=now,
                )
                if claimed:
                    _audit_reminder(hardware_request, _ATTEMPT_ACTION, None, now)
            if not claimed:
                continue
            ours = current.filter(return_reminder_sent_at=now)
            if not ours.exists():
                continue
            try:
                sent = notifications.notify_return_due(hardware_request)
            except Exception:
                _clear_claim(hardware_request, ours, now)
                raise
            if sent:
                _audit_reminder(hardware_request, "request.return_reminder_delivered", now, now)
                counts["sent"] += 1
                emit_notification(
                    hardware_request.makerspace,
                    level="warning",
                    event="loan.overdue",
                    title="Overdue loan reminder sent",
                    body=f"Request #{hardware_request.pk} is overdue; a reminder was sent.",
                )
                continue
            _clear_claim(hardware_request, ours, now)
            counts["skipped"] += 1

    return counts


def _clear_claim(request, ours, now):
    with transaction.atomic():
        if ours.update(return_reminder_sent_at=None):
            _audit_reminder(request, "request.return_reminder_released", now, None)


def _audit_reminder(request, action, before, after):
    audit.record(
        None, action, makerspace=request.makerspace, target=request,
        meta={
            "return_due_at": request.return_due_at.isoformat(),
            "before": {"return_reminder_sent_at": before.isoformat() if before else None},
            "after": {"return_reminder_sent_at": after.isoformat() if after else None},
        },
    )

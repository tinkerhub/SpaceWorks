"""Follow-up actions on machine service requests: manual payment and reprints."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.machines import role_scope
from apps.machines.models import MachineServiceRequest
from apps.machines.service_errors import ServiceInvalidTransition
from apps.machines.service_workflow_helpers import (
    _audit_transition,
    _locked_action_request,
    _notify_after_commit,
)
from apps.makerspaces import limits


def record_manual_payment(service_request, actor, *, authorize=None):
    with transaction.atomic():
        from apps.payments.models import Payment
        from apps.payments.reconciliation import mark_offline
        locked = _locked_action_request(service_request, authorize, finishing=True)
        payment = Payment.objects.select_for_update().filter(
            makerspace_id=locked.makerspace_id, subject_type=Payment.SubjectType.MACHINE_SERVICE_REQUEST,
            subject_id=locked.pk, status=Payment.Status.PENDING).first()
        if payment is None:
            raise ServiceInvalidTransition("Only pending payments can be recorded as paid.")
        mark_offline(payment, actor)
        _audit_transition(actor, locked, "manual_payment_recorded")
        return locked


def can_reprint_service_request(row):
    return row.status in {
        MachineServiceRequest.Status.FAILED,
        MachineServiceRequest.Status.COMPLETED,
        MachineServiceRequest.Status.COLLECTED,
    }


def create_reprint(service_request, actor, *, retry=None, authorize=None):
    """Create an accepted child request that retains the original attachment root."""
    with transaction.atomic():
        original = _locked_action_request(service_request, authorize)
        makerspace = original.makerspace
        if retry is not None and (existing := retry.find()) is not None:
            if authorize is not None and existing.assigned_machine_id and not role_scope.covers_service_request(actor, existing):
                raise NotFound()
            return existing
        if not can_reprint_service_request(original):
            raise ServiceInvalidTransition("Only terminal service requests can be reprinted.")
        limits.check_quota(makerspace, "machine_service_open", adding=1, no_key=True)
        limits.check_quota(makerspace, "machine_service_submit", adding=1, no_key=True)
        root = original.reprint_of or original
        child = MachineServiceRequest.objects.create(
            bucket=original.bucket, queue=original.queue, makerspace=original.makerspace, requester=original.requester, member=original.member,
            requester_name=original.requester_name, contact_email=original.contact_email, contact_phone=original.contact_phone,
            title=original.title, description=original.description, source_link=original.source_link,
            capability_payload=original.capability_payload, status=MachineServiceRequest.Status.ACCEPTED,
            assigned_machine=original.assigned_machine if original.bucket_id else None, accepted_by=actor,
            accepted_at=timezone.now(), estimated_minutes=original.estimated_minutes, planned_grams=original.planned_grams,
            accepted_copies=original.accepted_copies, reprint_of=root,
            **(retry.fields() if retry is not None else {}),
        )
        _audit_transition(actor, child, "reprint_created", extra={"reprint_of_id": root.pk})
        _notify_after_commit(child, "reprinted")
        return child

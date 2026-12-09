"""Transactional reconciliation for every payment subject type."""

from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import APIException, NotFound, PermissionDenied

from apps.accounts import rbac
from apps.audit import services as audit
from apps.makerspaces.models import Makerspace
from apps.makerspaces.role_services import _locked_actor_actions
from apps.payments import stripe_client  # noqa: F401
from apps.payments.models import Payment
from apps.payments.provider_closure import expire_checkout_best_effort

SUBJECT_ACTIONS = {
    Payment.SubjectType.MACHINE_SERVICE_REQUEST: rbac.Action.MANAGE_MACHINES,
    Payment.SubjectType.BOOKING: rbac.Action.MANAGE_BOOKINGS,
    Payment.SubjectType.EVENT_REGISTRATION: rbac.Action.MANAGE_EVENTS,
    Payment.SubjectType.MAKERSPACE_MEMBERSHIP: rbac.Action.MANAGE_MAKERSPACE,
}


class PaymentConflict(APIException):
    status_code = 409

    def __init__(self, payment_ids):
        self.detail = {
            "detail": "Only pending payments can be reconciled.",
            "code": "payment_terminal",
            "payment_ids": list(payment_ids),
        }


def list_payments(*, actor, makerspace_id, status=None, subject_type=None, refund_owed=None, include_late_refunds=False):
    queryset = rbac.scope_by_action(
        actor,
        rbac.Action.MANAGE_MAKERSPACE,
        Payment.objects.select_related("makerspace"),
        field="makerspace_id",
    ).filter(makerspace_id=makerspace_id)
    if status:
        queryset = queryset.filter(status=status)
    if subject_type:
        queryset = queryset.filter(subject_type=subject_type)
    if refund_owed:
        # Match the 1.0.0 staff list unless the caller can also act on late receipts.
        outstanding = Q(refund_due_at__isnull=False, refunded_at__isnull=True)
        if include_late_refunds:
            outstanding |= Q(late_refund_due_at__isnull=False, late_refunded_at__isnull=True)
        queryset = queryset.filter(outstanding)
    return queryset.order_by("-created_at", "-pk")


def mark_offline(payment, actor):
    return _compat_reconcile(
        actor=actor,
        payment=payment,
        target_status=Payment.Status.PAID_OFFLINE,
    )


def waive(payment, actor):
    return _compat_reconcile(
        actor=actor,
        payment=payment,
        target_status=Payment.Status.WAIVED,
    )


@transaction.atomic
def cancel_pending(*, makerspace, subject_type, subject_id, actor):
    """Cancel a subject's pending charge without affecting its domain workflow."""
    payments = Payment.objects.select_for_update().filter(
        makerspace=makerspace, subject_type=subject_type, subject_id=subject_id,
    )
    payments = payments.order_by("-created_at", "-pk")
    pending_dues = (
        payments.filter(status=Payment.Status.PENDING).first()
        if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP else None
    )
    payment = pending_dues or payments.first()
    if payment is None or payment.status != Payment.Status.PENDING:
        return payment
    closure = expire_checkout_best_effort(payment)
    payment.status = Payment.Status.CANCELED
    payment.save(
        update_fields=[
            "status",
            "stripe_checkout_session_expired_at",
            "updated_at",
        ]
    )
    audit.record(
        actor,
        "payment.canceled",
        makerspace=makerspace,
        target=payment,
        meta=_settlement_metadata(payment, closure),
    )
    return payment


def _compat_reconcile(*, payment, actor, target_status):
    current = Payment.objects.get(pk=payment.pk)
    if current.status != Payment.Status.PENDING:
        return current
    return reconcile_payments(
        actor=actor,
        makerspace_id=current.makerspace_id,
        payment_ids=[current.pk],
        target_status=target_status,
    )[0]


@transaction.atomic
def reconcile_payments(*, actor, makerspace_id, payment_ids, target_status):
    """Lock, validate, then reconcile a batch without partial mutations."""
    if target_status not in {Payment.Status.PAID_OFFLINE, Payment.Status.WAIVED}:
        raise ValueError("Unsupported reconciliation status.")

    makerspace = Makerspace.objects.select_for_update(no_key=True).filter(pk=makerspace_id).first()
    if makerspace is None:
        raise NotFound("Payment not found.")
    requested_ids = list(payment_ids)
    locked = list(
        Payment.objects.select_for_update(of=("self",))
        .select_related("makerspace")
        .filter(makerspace_id=makerspace_id, pk__in=requested_ids)
        .order_by("pk")
    )
    by_id = {payment.pk: payment for payment in locked}
    if len(by_id) != len(requested_ids):
        raise NotFound("Payment not found.")

    _require_subject_authority(actor, locked)
    terminal_ids = [payment.pk for payment in locked if payment.status != Payment.Status.PENDING]
    if terminal_ids:
        raise PaymentConflict(terminal_ids)

    action = (
        "payment.paid_offline"
        if target_status == Payment.Status.PAID_OFFLINE
        else "payment.waived"
    )
    for payment in locked:
        closure = expire_checkout_best_effort(payment)
        payment.status = target_status
        payment.save(
            update_fields=[
                "status",
                "stripe_checkout_session_expired_at",
                "updated_at",
            ]
        )
        audit.record(
            actor, action, makerspace=payment.makerspace, target=payment,
            meta=_settlement_metadata(payment, closure),
        )
    return [by_id[payment_id] for payment_id in requested_ids]


def reconciliation_authorized_ids(actor, payments):
    """Read-side action authority for rows already visible in the payment list."""
    authorized = set()
    for subject_type, action in SUBJECT_ACTIONS.items():
        ids = {payment.pk for payment in payments if payment.subject_type == subject_type}
        if ids:
            authorized.update(
                rbac.scope_by_action(
                    actor, action, Payment.objects.filter(pk__in=ids), field="makerspace_id",
                ).values_list("pk", flat=True)
            )
    machine_payments = [
        payment for payment in payments
        if payment.pk in authorized and payment.subject_type == Payment.SubjectType.MACHINE_SERVICE_REQUEST
    ]
    return authorized - _unscoped_machine_payment_ids(actor, machine_payments)


def _require_subject_authority(actor, payments):
    locked_actions = _locked_actor_actions(actor, payments[0].makerspace) if payments else set()
    supported = [payment for payment in payments if payment.subject_type in SUBJECT_ACTIONS]
    if any(SUBJECT_ACTIONS[payment.subject_type] not in locked_actions for payment in supported):
        raise PermissionDenied("Payment action is not permitted.")
    if reconciliation_authorized_ids(actor, supported) != {payment.pk for payment in supported}:
        raise PermissionDenied("Payment action is not permitted.")
    if len(supported) != len(payments):
        raise PermissionDenied("Payment subject type is not supported.")


def _unscoped_machine_payment_ids(actor, machine_payments):
    """MANAGE_MACHINES is scoped per role, so a charge follows its service job."""
    from apps.machines.models import MachineServiceRequest
    from apps.machines.role_scope import EXEMPT, manage_scopes_for, scoped_service_requests

    subject_ids = {payment.subject_id for payment in machine_payments}
    if not subject_ids:
        return set()
    requests = MachineServiceRequest.objects.filter(pk__in=subject_ids)
    live_ids = set(requests.values_list("pk", flat=True))
    covered = set(
        scoped_service_requests(
            actor,
            requests,
            set(requests.values_list("makerspace_id", flat=True)),
        ).values_list("pk", flat=True)
    )
    # A purged request has no machine or type to scope. Only already-exempt actors
    # may reconcile these retained charges.
    orphaned = subject_ids - live_ids
    scopes = manage_scopes_for(actor, {
        payment.makerspace_id for payment in machine_payments if payment.subject_id in orphaned
    }) if orphaned else {}
    return {
        payment.pk for payment in machine_payments
        if payment.subject_id not in covered and (
            payment.subject_id not in orphaned or scopes.get(payment.makerspace_id) is not EXEMPT
        )
    }


def _settlement_metadata(payment, closure):
    return {
        "subject_type": payment.subject_type, "subject_id": payment.subject_id,
        "amount": str(payment.amount), "currency": payment.currency,
        "provider_closure": closure,
        "before": {"status": Payment.Status.PENDING},
        "after": {"status": payment.status},
    }

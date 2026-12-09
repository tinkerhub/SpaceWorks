"""Membership-dues boundary; payment failures never affect activation."""

from django.db import IntegrityError, transaction

from apps.payments.availability import online_payments_enabled
from apps.payments.models import MakerspacePaymentSettings, Payment
from apps.payments.recovery import record_charge_failure, release_with_recovery
from apps.payments.services import create_checkout, create_payment


def create_for_active_membership(membership, actor):
    makerspace = membership.makerspace
    currency = None
    try:
        with transaction.atomic():
            if (
                makerspace.membership_dues_amount <= 0
                or not online_payments_enabled(makerspace, "membership")
            ):
                return None
            currency = MakerspacePaymentSettings.for_makerspace(makerspace).default_currency
            payment = _get_or_create(membership, actor or membership.user, currency=currency)
            if payment.status == Payment.Status.PENDING:
                _schedule_checkout(payment)
            return payment
    except Exception:
        # Never fails the membership workflow, but must not vanish without a trace either:
        # the charge simply does not exist and staff would otherwise never learn why.
        record_charge_failure(
            makerspace=makerspace, subject=membership,
            subject_type=Payment.SubjectType.MAKERSPACE_MEMBERSHIP, actor=actor,
            amount=makerspace.membership_dues_amount, currency=currency,
            activated_at=membership.activated_at,
        )
        return None


def _get_or_create(membership, actor, *, currency, amount=None):
    """The OPEN dues charge for this activation, raising a fresh one when none is open.

    Called only when a membership becomes active (first join or a reactivation). Every
    activation period owes its own dues: a revoked member who is let back in must not
    inherit the cancelled or already-paid charge of the earlier period, which used to
    leave them active with nothing raised. Old charges stay untouched as history -- a
    terminal `Payment` is immutable. An already-PENDING charge (a retried activation, or
    a revoke whose best-effort cancel failed) is reused rather than duplicated, and the
    partial unique constraint `payment_one_open_membership_dues` makes that race-safe.
    The amount is the makerspace's dues in force NOW, not the earlier charge's.
    """
    makerspace = membership.makerspace
    lookup = {
        "makerspace": makerspace,
        "subject_type": Payment.SubjectType.MAKERSPACE_MEMBERSHIP,
        "subject_id": membership.pk,
    }
    open_charge = {**lookup, "status": Payment.Status.PENDING}
    existing = Payment.objects.filter(**open_charge).order_by("-created_at", "-pk").first()
    if existing is not None:
        return existing
    try:
        with transaction.atomic():
            return create_payment(
                **lookup,
                member=membership.user,
                amount=makerspace.membership_dues_amount if amount is None else amount,
                currency=currency,
                created_by=actor,
                subject_label="Membership dues",
                activation_at=membership.activated_at,
            )
    except IntegrityError:
        return Payment.objects.get(**open_charge)


def _schedule_checkout(payment):
    def create_safely():
        try:
            create_checkout(payment)
        except Exception:
            pass

    transaction.on_commit(create_safely)


def cancel_for_membership(membership, actor):
    return release_with_recovery(
        makerspace=membership.makerspace, subject=membership,
        subject_type=Payment.SubjectType.MAKERSPACE_MEMBERSHIP,
        actor=actor, reason="membership_revoked",
    )

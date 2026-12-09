"""Operator retry for audited payment follow-up failures."""

from django.core.management.base import CommandError
from django.db import transaction

from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.makerspaces.models import Makerspace, MakerspaceMembership
from apps.payments.models import MakerspacePaymentSettings, Payment
from apps.payments.recovery import CHARGE_FAILED, RELEASE_FAILED, charge_for_subject, release_payment
from apps.payments.services import create_checkout
from apps.payments.subject_state import subject_closed
from apps.tenant_migration.gate_runtime import assert_write_allowed


RECOVERED = "payment.followup_recovered"


@transaction.atomic
def retry_followup(audit_id):
    failure = AuditLog.objects.filter(pk=audit_id, action__in=(RELEASE_FAILED, CHARGE_FAILED)).first()
    if failure is None or failure.makerspace_id is None:
        raise CommandError("Payment failure audit row not found.")
    assert_write_allowed(failure.makerspace_id)
    meta = failure.meta
    subject_type, subject_id = meta["subject_type"], meta["subject_id"]

    # Domain lock order matches the original writer. The tenant serializes membership
    # reactivation and the event/space lock serializes booking and registration changes.
    subject, makerspace = _lock_subject(subject_type, subject_id, failure.makerspace_id)
    prior = AuditLog.objects.filter(
        makerspace=makerspace, action=RECOVERED, meta__failure_audit_id=audit_id,
    ).first()
    if prior:
        return prior.target_id
    if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP and (
        (subject.activated_at.isoformat() if subject.activated_at else None) != meta["activated_at"]
    ):
        raise CommandError("The membership is in a different activation period.")

    if failure.action == RELEASE_FAILED:
        payment = charge_for_subject(makerspace, subject_type, subject_id)
        if payment is None or not subject_closed(payment):
            raise CommandError("There is no charge for a closed subject to release.")
        payment = release_payment(
            makerspace=makerspace, subject_type=subject_type, subject_id=subject_id,
            actor=failure.actor, reason=meta["reason"],
        )
    else:
        payment = _retry_charge(subject, makerspace, failure)
    record(
        failure.actor, RECOVERED, makerspace=makerspace, target=payment,
        meta={"failure_audit_id": audit_id, "subject_id": subject_id, "subject_type": subject_type},
    )
    return payment.pk


def _lock_subject(subject_type, pk, makerspace_id):
    if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP:
        makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace_id)
        subject = MakerspaceMembership.objects.select_for_update().filter(
            makerspace=makerspace, pk=pk,
        ).first()
    elif subject_type == Payment.SubjectType.EVENT_REGISTRATION:
        from apps.events.models import EventRegistration
        from apps.events.services import _locked_event

        event_id = EventRegistration.objects.filter(
            pk=pk, event__makerspace_id=makerspace_id,
        ).values_list("event_id", flat=True).first()
        if event_id is None:
            raise CommandError("Registration no longer exists.")
        event = _locked_event(event_id)
        makerspace = event.makerspace
        subject = EventRegistration.objects.select_for_update().filter(pk=pk, event=event).first()
        if subject:
            subject.event = event
    elif subject_type == Payment.SubjectType.BOOKING:
        from apps.bookings.models import Booking
        from apps.bookings.services_bookings import _locked_booking

        booking = Booking.objects.filter(pk=pk, space__makerspace_id=makerspace_id).first()
        if booking is None:
            raise CommandError("Booking no longer exists.")
        space, subject = _locked_booking(booking)
        makerspace = space.makerspace
        subject.space = space
    else:
        raise CommandError("Unsupported payment subject.")
    if subject is None:
        raise CommandError("Payment subject no longer exists.")
    return subject, makerspace


def _retry_charge(subject, makerspace, failure):
    from apps.events.models import Event, EventRegistration
    from apps.payments.availability import online_payments_enabled

    meta = failure.meta
    subject_type = meta["subject_type"]
    currency = meta["currency"] or MakerspacePaymentSettings.for_makerspace(makerspace).default_currency
    if subject_type == Payment.SubjectType.EVENT_REGISTRATION:
        from apps.events.service_payments import _get_or_create

        if subject.event.status == Event.Status.CANCELLED or subject.status not in (
            EventRegistration.Status.REGISTERED, EventRegistration.Status.ATTENDED,
        ):
            raise CommandError("The event registration is no longer chargeable.")
        domain, activation, member = "events", None, subject.member
    elif subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP:
        from apps.makerspaces.membership_payments import _get_or_create

        if subject.status != "active":
            raise CommandError("The membership is no longer active.")
        domain, activation, member = "membership", subject.activated_at, subject.user
    else:
        raise CommandError("Charge creation retry is unavailable for this subject.")
    payment = charge_for_subject(makerspace, subject_type, subject.pk, activated_at=activation)
    if payment is None:
        if member is None or not online_payments_enabled(makerspace, domain):
            raise CommandError("Online charging is unavailable for this subject.")
        payment = _get_or_create(subject, failure.actor or member, amount=meta["amount"], currency=currency)
    if payment.status == Payment.Status.PENDING:
        create_checkout(payment)
    return payment

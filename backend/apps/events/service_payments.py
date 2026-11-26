"""Event charging boundary; payment failures never affect registration."""

import logging

from django.db import IntegrityError, transaction

from apps.payments.availability import online_payments_enabled
from apps.payments.models import MakerspacePaymentSettings, Payment
from apps.payments.reconciliation import cancel_pending
from apps.payments.services import create_checkout, create_payment

logger = logging.getLogger(__name__)


def create_for_registered_registration(registration, actor):
    try:
        event = registration.event
        member = registration.member
        if (
            member is None
            or event.payment_amount <= 0
            or not online_payments_enabled(event.makerspace, "events")
        ):
            return None
        payment = _get_or_create(registration, actor or member)
        if payment.status == Payment.Status.PENDING:
            _schedule_checkout(payment)
        return payment
    except Exception:
        return None


def _get_or_create(registration, created_by):
    event = registration.event
    lookup = {
        "makerspace": event.makerspace,
        "subject_type": Payment.SubjectType.EVENT_REGISTRATION,
        "subject_id": registration.pk,
    }
    existing = Payment.objects.filter(**lookup).first()
    if existing is not None:
        return existing
    currency = MakerspacePaymentSettings.for_makerspace(
        event.makerspace
    ).default_currency
    try:
        with transaction.atomic():
            # Routing is stamped now because a purge may later clear the registration's
            # provenance. `payment_via_makerspace` is read FIRST and is the whole point of
            # that column: a waitlisted registration reaches this line only at promotion,
            # potentially after the collaborator purged `events` and nulled the provenance,
            # and falling back to the host would route the charge to a space the visiting
            # member cannot reach.
            return create_payment(
                **lookup,
                member=registration.member,
                via_makerspace=(
                    registration.payment_via_makerspace
                    or registration.registered_via_makerspace
                    or event.makerspace
                ),
                amount=event.payment_amount,
                currency=currency,
                created_by=created_by,
                subject_label=event.title,
            )
    except IntegrityError:
        return Payment.objects.get(**lookup)


def _schedule_checkout(payment):
    def create_safely():
        try:
            create_checkout(payment)
        except Exception:
            pass

    transaction.on_commit(create_safely)


def cancel_for_registration(registration, actor):
    try:
        return cancel_pending(
            makerspace=registration.event.makerspace,
            subject_type=Payment.SubjectType.EVENT_REGISTRATION,
            subject_id=registration.pk,
            actor=actor,
        )
    except Exception:
        return None


PAID_STATUSES = (
    Payment.Status.PAID_ONLINE,
    Payment.Status.PAID_OFFLINE,
)


def cancel_for_event(event, actor):
    """Cancel every registrant's pending charge when the whole event is cancelled.

    Returns ``(cancelled_payment_ids, paid_count)``. Paid rows are deliberately left
    alone (a refund is a staff decision, not an automatic side effect); the count is
    returned so the caller can put it in the cancel audit entry. Each cancellation runs
    in its own savepoint so one bad row cannot poison the caller's transaction, and
    failures are logged rather than raised -- the checkout boundary independently
    refuses to charge for a cancelled event.
    """
    from apps.events.models import EventRegistration

    rows = Payment.objects.filter(
        makerspace=event.makerspace,
        subject_type=Payment.SubjectType.EVENT_REGISTRATION,
        subject_id__in=EventRegistration.objects.filter(event=event).values("pk"),
    )
    cancelled = []
    for payment in rows.filter(status=Payment.Status.PENDING).order_by("pk"):
        try:
            with transaction.atomic():
                result = cancel_pending(
                    makerspace=event.makerspace,
                    subject_type=Payment.SubjectType.EVENT_REGISTRATION,
                    subject_id=payment.subject_id,
                    actor=actor,
                )
        except Exception:
            logger.warning(
                "event_cancel_payment_cancel_failed",
                extra={"event_id": event.pk, "payment_id": payment.pk},
                exc_info=True,
            )
            continue
        if result is not None and result.status == Payment.Status.CANCELED:
            cancelled.append(result.pk)
    return cancelled, rows.filter(status__in=PAID_STATUSES).count()


def registration_event_cancelled(registration_id):
    """True when the registration's event was cancelled; checkout uses it to refuse.

    Cancelling an event cancels its pending charges, but a row that escaped (a legacy
    cancellation, a failed savepoint above) must still never become payable.
    """
    from apps.events.models import Event, EventRegistration

    return EventRegistration.objects.filter(
        pk=registration_id, event__status=Event.Status.CANCELLED
    ).exists()

"""Cancelling an event must stop its registrants' charges from being payable."""

from decimal import Decimal

import pytest

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.events import services
from apps.events.models import Event
from apps.payments.models import Payment
from apps.payments.services import create_checkout_url
from tests.events.test_services import make_actor, make_event, make_registration, make_space

pytestmark = pytest.mark.django_db


def make_payment(event, registration, status=Payment.Status.PENDING):
    member = User.objects.create_user(username=f"payer-{registration.pk}")
    return Payment.objects.create(
        makerspace=event.makerspace,
        subject_type=Payment.SubjectType.EVENT_REGISTRATION,
        subject_id=registration.pk,
        member=member,
        amount=Decimal("5.00"),
        currency="usd",
        created_by=member,
        status=status,
    )


def test_cancel_cancels_pending_charges_leaves_paid_ones_and_audits_both():
    space, actor = make_space("cancel-payments"), make_actor()
    event = make_event(space)
    pending = make_payment(event, make_registration(event, "a@example.com"))
    paid = make_payment(
        event, make_registration(event, "b@example.com"), Payment.Status.PAID_ONLINE
    )
    other_event = make_event(space, title="Unrelated")
    untouched = make_payment(other_event, make_registration(other_event, "c@example.com"))

    services.cancel(event, actor=actor)

    pending.refresh_from_db()
    paid.refresh_from_db()
    untouched.refresh_from_db()
    assert pending.status == Payment.Status.CANCELED
    assert paid.status == Payment.Status.PAID_ONLINE
    assert untouched.status == Payment.Status.PENDING
    audit = AuditLog.objects.get(action="event.cancelled")
    assert audit.meta["cancelled_payment_ids"] == [pending.pk]
    assert audit.meta["paid_payment_count"] == 1
    assert AuditLog.objects.filter(action="payment.canceled").count() == 1


def test_cancel_without_charges_records_empty_payment_meta():
    space, actor = make_space("cancel-no-payments"), make_actor()
    event = make_event(space)
    make_registration(event, "free@example.com")

    services.cancel(event, actor=actor)

    audit = AuditLog.objects.get(action="event.cancelled")
    assert (audit.meta["cancelled_payment_ids"], audit.meta["paid_payment_count"]) == ([], 0)


def test_checkout_refuses_a_still_pending_charge_for_a_cancelled_event():
    """Defensive: a row that escaped cancellation still never gets a payment link."""
    space = make_space("cancel-checkout")
    event = make_event(space)
    payment = make_payment(event, make_registration(event, "late@example.com"))
    event.status = Event.Status.CANCELLED
    event.save(update_fields=["status"])

    assert create_checkout_url(payment.pk) == ""
    payment.refresh_from_db()
    assert payment.status == Payment.Status.PENDING
    assert not (payment.checkout_url or payment.stripe_checkout_url)

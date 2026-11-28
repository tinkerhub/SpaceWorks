"""Re-registering after a cancellation must raise a FRESH charge.

The bug: `register()` revived the cancelled row, and the charge lookup is per subject row,
so it found the row's CANCELLED charge and created nothing -- a free seat. A re-registration
is now a new row with its own charge; the cancelled row and its cancelled charge stay as
history (provenance and audit trail untouched).
"""

from decimal import Decimal

import pytest

from apps.events import services
from apps.events.models import EventRegistration
from apps.payments.models import Payment
from apps.payments.reconciliation import mark_offline
from tests.events.collab_helpers import client_for, make_event, make_member, make_space, make_staff
from tests.events.test_registration_cancel_api import cancel_url, enable_event_payments

pytestmark = pytest.mark.django_db


def paid_event(slug, amount="15.00"):
    space = make_space(slug)
    enable_event_payments(space)
    event = make_event(space, is_public=True)
    event.payment_amount = Decimal(amount)
    event.save(update_fields=["payment_amount"])
    return space, event


def charges(event):
    return Payment.objects.filter(
        subject_type=Payment.SubjectType.EVENT_REGISTRATION,
        subject_id__in=EventRegistration.objects.filter(event=event).values("pk"),
    ).order_by("pk")


def test_register_cancel_reregister_raises_a_new_pending_charge():
    space, event = paid_event("rereg-fresh-charge")
    member = make_member(space)
    first = services.register(event, member=member, actor=member, staff_registration=True)
    services.cancel_registration(first, actor=member)

    second = services.register(event, member=member, actor=member, staff_registration=True)

    assert second.pk != first.pk
    first.refresh_from_db()
    assert first.status == EventRegistration.Status.CANCELLED
    assert second.status == EventRegistration.Status.REGISTERED
    old, new = list(charges(event))
    assert (old.subject_id, old.status) == (first.pk, Payment.Status.CANCELED)
    assert (new.subject_id, new.status) == (second.pk, Payment.Status.PENDING)
    assert new.amount == Decimal("15.00") and new.member == member


def test_reregistering_through_the_member_cancel_route_also_charges_again():
    space, event = paid_event("rereg-http")
    member = make_member(space)
    first = services.register(event, member=member, actor=member, staff_registration=True)
    assert client_for(member).post(cancel_url(space, first), {}, format="json").status_code == 200

    services.register(event, member=member, actor=member, staff_registration=True)

    assert [row.status for row in charges(event)] == [Payment.Status.CANCELED, Payment.Status.PENDING]


def test_paid_then_cancelled_then_reregistered_keeps_the_refund_owed_and_charges_again():
    space, event = paid_event("rereg-paid")
    member, desk = make_member(space), make_staff(space, "desk")
    first = services.register(event, member=member, actor=member, staff_registration=True)
    mark_offline(charges(event).get(), desk)
    services.cancel_registration(first, actor=member)

    services.register(event, member=member, actor=member, staff_registration=True)

    old, new = list(charges(event))
    assert old.status == Payment.Status.PAID_OFFLINE and old.refund_due_at is not None
    assert new.status == Payment.Status.PENDING and new.refund_due_at is None


def test_a_live_registration_is_still_a_duplicate_not_a_second_row():
    space, event = paid_event("rereg-duplicate")
    member = make_member(space)
    services.register(event, member=member, actor=member, staff_registration=True)
    from apps.events.exceptions import DuplicateRegistration

    with pytest.raises(DuplicateRegistration):
        services.register(event, member=member, actor=member, staff_registration=True)
    assert EventRegistration.objects.filter(event=event, member=member).count() == 1
    assert charges(event).count() == 1

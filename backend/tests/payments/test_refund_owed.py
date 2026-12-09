"""Refund-owed bookkeeping: cancelled paid charges are visible and closable by staff."""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.bookings import services_bookings
from apps.payments.models import Payment
from apps.payments.reconciliation import mark_offline
from tests.bookings.test_admin_api import client_for, grant, user
from tests.payments.test_track3_booking_event_charging import (
    bookable, create_booking, enable_payments, member_with_phone,
)
from tests.return_helpers import make_space

pytestmark = pytest.mark.django_db


def base(space):
    return f"/api/v1/admin/makerspace/{space.pk}/payments"


def paid_cancelled_booking(slug):
    space = make_space(slug)
    enable_payments(space, "bookings")
    manager = user(f"{slug}-manager")
    grant(manager, space)
    member = member_with_phone(f"{slug}-member", space)
    booking = create_booking(bookable(space), member)
    payment = Payment.objects.get(subject_type=Payment.SubjectType.BOOKING, subject_id=booking.pk)
    mark_offline(payment, manager)
    services_bookings.cancel_booking(booking, actor=manager)
    payment.refresh_from_db()
    return space, manager, member, payment


def test_staff_cancel_of_a_paid_booking_marks_refund_owed_without_touching_status():
    space, manager, _member, payment = paid_cancelled_booking("refund-staff-cancel")
    assert payment.status == Payment.Status.PAID_OFFLINE
    assert payment.refund_due_at is not None and payment.refunded_at is None
    entry = AuditLog.objects.get(
        action="payment.refund_due", makerspace=space,
        target_type="payments.payment", target_id=str(payment.pk),
    )
    assert entry.actor == manager and entry.meta == {
        "reason": "booking_cancelled", "subject_type": "booking", "subject_id": payment.subject_id,
        "amount": str(payment.amount), "currency": payment.currency,
        "before": {"status": Payment.Status.PAID_OFFLINE, "refund_due_at": None},
        "after": {"status": Payment.Status.PAID_OFFLINE, "refund_due_at": payment.refund_due_at.isoformat()},
    }


def test_owed_list_filter_mark_refunded_and_idempotent_repeat():
    space, manager, _member, payment = paid_cancelled_booking("refund-mark")
    client = client_for(manager)

    owed = client.get(f"{base(space)}?refund_owed=true")
    assert owed.status_code == 200
    assert [row["id"] for row in owed.data["results"]] == [payment.pk]
    assert owed.data["results"][0]["refund_due_at"] is not None

    first = client.post(f"{base(space)}/{payment.pk}/mark-refunded")
    again = client.post(f"{base(space)}/{payment.pk}/mark-refunded")

    assert first.status_code == again.status_code == 200
    assert first.data["refunded_at"] is not None
    assert first.data["refunded_at"] == again.data["refunded_at"]
    assert AuditLog.objects.filter(action="payment.refunded").count() == 1
    assert client.get(f"{base(space)}?refund_owed=true").data["results"] == []
    payment.refresh_from_db()
    assert payment.status == Payment.Status.PAID_OFFLINE


def test_mark_refunded_refuses_a_charge_with_no_refund_owed():
    space = make_space("refund-not-due")
    enable_payments(space, "bookings")
    manager = user("refund-not-due-manager")
    grant(manager, space)
    member = member_with_phone("refund-not-due-member", space)
    booking = create_booking(bookable(space), member)
    payment = Payment.objects.get(subject_type=Payment.SubjectType.BOOKING, subject_id=booking.pk)
    mark_offline(payment, manager)

    response = client_for(manager).post(f"{base(space)}/{payment.pk}/mark-refunded")

    assert response.status_code == 409 and response.data["code"] == "refund_not_due"
    assert not AuditLog.objects.filter(action="payment.refunded").exists()


def test_mark_refunded_is_scoped_and_absent_with_payments_off():
    space, manager, _member, payment = paid_cancelled_booking("refund-scope")
    foreign = user("refund-scope-foreign")
    grant(foreign, make_space("refund-scope-elsewhere"))
    url = f"{base(space)}/{payment.pk}/mark-refunded"
    assert client_for(foreign).post(url).status_code == 404
    space.enabled_modules = [key for key in space.enabled_modules if key != "payments"]
    space.save(update_fields=["enabled_modules"])
    assert client_for(manager).post(url).status_code == 400
    payment.refresh_from_db()
    assert payment.refunded_at is None


def test_member_history_shows_the_refund_markers():
    space, _manager, member, payment = paid_cancelled_booking("refund-member-view")
    response = client_for(member).get(f"/api/v1/member/makerspaces/{space.pk}/payments")
    assert response.status_code == 200
    row = next(item for item in response.data if item["id"] == payment.pk)
    assert row["refund_due_at"] is not None and row["refunded_at"] is None


def test_refund_markers_are_write_once_in_the_model_and_the_database():
    _space, _manager, _member, payment = paid_cancelled_booking("refund-write-once")
    payment.refund_due_at = timezone.now() + timedelta(days=1)
    with pytest.raises(ValidationError):
        payment.save()
    # The terminal-guard trigger enforces it below the ORM too.
    with pytest.raises(DatabaseError), transaction.atomic():
        Payment.objects.filter(pk=payment.pk).update(refund_due_at=None)


def test_refund_due_requires_a_paid_charge_in_the_database():
    space = make_space("refund-only-paid")
    enable_payments(space, "bookings")
    member = member_with_phone("refund-only-paid-member", space)
    booking = create_booking(bookable(space), member)
    pending = Payment.objects.get(subject_type=Payment.SubjectType.BOOKING, subject_id=booking.pk)
    with pytest.raises(DatabaseError), transaction.atomic():
        Payment.objects.filter(pk=pending.pk).update(refund_due_at=timezone.now())


def test_staff_payment_list_is_paginated_at_24():
    space = make_space("refund-pagination")
    enable_payments(space, "bookings")
    manager = user("refund-pagination-manager")
    grant(manager, space)
    member = member_with_phone("refund-pagination-member", space)
    room = bookable(space)
    start = timezone.now() + timedelta(days=1)
    for index in range(25):
        services_bookings.create_booking(
            room, starts_at=start + timedelta(hours=index * 2),
            ends_at=start + timedelta(hours=index * 2 + 1), member=member,
        )
    client = client_for(manager)
    first = client.get(base(space))
    second = client.get(f"{base(space)}?page=2")
    assert first.data["count"] == 25 and len(first.data["results"]) == 24
    assert first.data["next"] and first.data["previous"] is None
    assert len(second.data["results"]) == 1

from unittest.mock import Mock

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.audit.models import AuditLog
from apps.bookings.models import Booking
from apps.bookings.services_bookings import cancel_booking
from apps.machines import service_workflow
from apps.machines.models import MachineServiceRequest
from apps.payments.models import Payment
from apps.payments.serializers import StaffPaymentSerializer
from tests.payments.test_machine_payments import payment_for
from tests.payments.test_reconciliation import payment
from tests.return_helpers import authenticated_client, make_member, make_space
from tests.test_machine_service_api import list_url, request_row


pytestmark = pytest.mark.django_db

PROVIDER_URL = "https://provider.example/payment"
LEGACY_URL = "https://checkout.stripe.example/payment"


@pytest.mark.parametrize(
    ("provider", "stripe_provider", "url_field", "url"),
    [
        (Payment.Provider.STRIPE, Payment.StripeProvider.RAW, "stripe_checkout_url", LEGACY_URL),
        (Payment.Provider.RAZORPAY, Payment.StripeProvider.RAW, "checkout_url", PROVIDER_URL),
        (Payment.Provider.STRIPE, Payment.StripeProvider.CONNECT, "stripe_checkout_url", LEGACY_URL),
    ],
    ids=["stripe", "razorpay", "stripe-connect-without-settings"],
)
def test_member_checkout_hides_saved_link_after_failed_payment_release(
    monkeypatch, provider, stripe_provider, url_field, url,
):
    space = make_space("pending-link-checkout")
    member = make_member("pending-link-member", space)
    row = payment(space, member, Payment.SubjectType.BOOKING, 1)
    Payment.objects.filter(pk=row.pk).update(
        provider=provider, stripe_provider=stripe_provider, **{url_field: url},
    )
    Booking.objects.filter(pk=row.subject_id).update(status=Booking.Status.CONFIRMED)
    booking = Booking.objects.get(pk=row.subject_id)
    client = authenticated_client(member)
    path = f"/api/v1/member/makerspaces/{space.pk}/payments/{row.pk}/checkout"
    source_lookup = Mock()
    monkeypatch.setattr("apps.payments.services.source_for_payment", source_lookup)

    open_checkout = client.post(path)
    assert open_checkout.status_code == 200
    assert open_checkout.data == {"checkout_url": url}

    monkeypatch.setattr(
        "apps.payments.recovery.release_payment",
        Mock(side_effect=RuntimeError("Payment release failed")),
    )
    assert cancel_booking(booking, actor=member).status == Booking.Status.CANCELLED
    row.refresh_from_db()
    assert row.status == Payment.Status.PENDING
    assert getattr(row, url_field) == url
    assert AuditLog.objects.filter(
        makerspace=space, action="payment.release_failed", meta__payment_id=row.pk,
    ).exists()

    closed_checkout = client.post(path)
    assert closed_checkout.status_code == 404
    assert "checkout_url" not in closed_checkout.data
    assert url not in closed_checkout.content.decode()
    source_lookup.assert_not_called()


def _subject_reads(queries, model):
    return sum(f'FROM "{model._meta.db_table}"' in query["sql"] for query in queries)


def test_member_history_batches_closure_checks_and_hides_cancelled_links():
    space = make_space("payment-checkout-history")
    member = make_member("payment-checkout-member", space)
    other_member = make_member("payment-checkout-other", space)
    client = authenticated_client(member)
    path = f"/api/v1/member/makerspaces/{space.pk}/payments"
    expected = {}

    def add_booking(member, index, *, cancelled, has_url):
        row = payment(space, member, Payment.SubjectType.BOOKING, index)
        if cancelled:
            Booking.objects.filter(pk=row.subject_id).update(status=Booking.Status.CANCELLED)
        if has_url:
            Payment.objects.filter(pk=row.pk).update(checkout_url=PROVIDER_URL, stripe_checkout_url=LEGACY_URL)
        return row.pk

    def measure():
        with CaptureQueriesContext(connection) as queries:
            response = client.get(path)
        assert response.status_code == 200, response.data
        assert {entry["id"]: entry["checkout_url"] for entry in response.data} == expected
        return _subject_reads(queries, Booking)

    add_booking(other_member, 0, cancelled=False, has_url=True)
    expected[add_booking(member, 1, cancelled=False, has_url=True)] = PROVIDER_URL
    expected[add_booking(member, 2, cancelled=True, has_url=True)] = ""
    few_queries = measure()

    for index in range(3, 9):
        expected[add_booking(member, index, cancelled=False, has_url=True)] = PROVIDER_URL
    expected[add_booking(member, 9, cancelled=False, has_url=False)] = ""

    # One booking read supplies labels and one supplies closure for the whole response.
    assert measure() == few_queries == 2


def test_staff_queue_reuses_request_state_to_hide_cancelled_links():
    space = make_space("payment-checkout-service")
    manager = make_member("payment-checkout-manager", space)
    client = authenticated_client(manager)
    expected = {}

    def add_request(*, cancelled, has_url):
        row = request_row(space, manager)
        if cancelled:
            service_workflow.accept(row, manager)
            row = service_workflow.cancel(row, manager, reason="Historical cancelled service")
        # A legacy pending receipt can still carry a saved link after the job is closed.
        charge = payment_for(row, manager)
        if has_url:
            Payment.objects.filter(pk=charge.pk).update(stripe_checkout_url=LEGACY_URL)
        expected[row.pk] = "" if cancelled or not has_url else LEGACY_URL

    def measure():
        assert client.get(list_url(space)).status_code == 200
        with CaptureQueriesContext(connection) as queries:
            response = client.get(list_url(space))
        assert response.status_code == 200, response.data
        assert {entry["id"]: entry["payment"]["checkout_url"] for entry in response.data} == expected
        return _subject_reads(queries, MachineServiceRequest)

    add_request(cancelled=False, has_url=True)
    add_request(cancelled=True, has_url=True)
    few_queries = measure()

    for _ in range(4):
        add_request(cancelled=False, has_url=True)
    add_request(cancelled=False, has_url=False)

    assert measure() == few_queries


def test_single_payment_falls_back_to_live_state_only_when_a_saved_link_can_show(django_assert_num_queries):
    space = make_space("payment-checkout-single")
    member = make_member("payment-checkout-single-member", space)
    row = payment(space, member, Payment.SubjectType.BOOKING, 1)

    with django_assert_num_queries(0):
        assert StaffPaymentSerializer(row).data["checkout_url"] == ""

    row.stripe_checkout_url = LEGACY_URL
    with django_assert_num_queries(1):
        assert StaffPaymentSerializer(row).data["checkout_url"] == LEGACY_URL

    Booking.objects.filter(pk=row.subject_id).update(status=Booking.Status.REJECTED)
    with django_assert_num_queries(1):
        assert StaffPaymentSerializer(row).data["checkout_url"] == ""

    row.status = Payment.Status.PAID_OFFLINE
    with django_assert_num_queries(0):
        assert StaffPaymentSerializer(row).data["checkout_url"] == ""

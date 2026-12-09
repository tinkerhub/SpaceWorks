import json
from unittest.mock import Mock

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.bookings.models import Booking
from apps.events.models import EventRegistration
from apps.payments.credential_validation import update_payment_settings, update_platform_payment_settings
from apps.payments.models import MakerspacePaymentSettings, Payment, PlatformStripeConnectSettings
from apps.payments.refunds import mark_refund_due
from apps.payments.resolution import source_for_payment
from apps.payments.services import apply_webhook_event, create_checkout_url
from apps.payments.services_mobile import create_mobile_intent
from tests.payments.test_archived_space_payments import _stripe_signature
from tests.payments.test_models import configured_settings
from tests.payments.test_reconciliation import action_url, custom_actor, list_url, payment
from tests.payments.test_terminal_payment_remediation import native_payment, paid_event
from tests.return_helpers import authenticated_client, make_member, make_space


pytestmark = pytest.mark.django_db


def hosted_capture(row, event_id="evt-commerce-hosted"):
    return {
        "id": event_id, "object": "event", "type": "checkout.session.completed",
        "data": {"object": {
            "id": row.stripe_checkout_session_id, "payment_status": "paid",
            "payment_intent": f"pi_hosted_{row.pk}", "amount_total": 1250, "currency": "usd",
        }},
    }


@pytest.mark.parametrize("subject_type", [Payment.SubjectType.BOOKING, Payment.SubjectType.EVENT_REGISTRATION])
def test_closed_subject_allows_legacy_saved_url_but_refuses_new_checkout_and_native_intent(monkeypatch, subject_type):
    space = make_space(f"closed-checkout-{subject_type}")
    member = make_member(f"closed-user-{subject_type}", space)
    row = payment(space, member, subject_type, 1)
    model = Booking if subject_type == Payment.SubjectType.BOOKING else EventRegistration
    model.objects.filter(pk=row.subject_id).update(status=model.Status.CANCELLED)
    url = "https://checkout.stripe.test/previously-created"
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_url=url)
    provider = Mock(side_effect=AssertionError("Closed subject reached provider"))
    monkeypatch.setattr("apps.payments.stripe_client.create_payment_intent", provider)
    monkeypatch.setattr("apps.payments.stripe_client.create_checkout_session", provider)

    assert create_checkout_url(row.pk, actor=member) == ""
    path = f"/api/v1/member/makerspaces/{space.pk}/payments/{row.pk}/checkout"
    client = authenticated_client(member)
    response = client.post(path)
    assert response.status_code == 200 and response.data == {"checkout_url": url}
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_url="")
    assert client.post(path).status_code == 404
    with pytest.raises(Payment.DoesNotExist):
        create_mobile_intent(row.pk, actor=member)
    provider.assert_not_called()


@pytest.mark.parametrize("initial_status", [Payment.Status.CANCELED, Payment.Status.PENDING, Payment.Status.WAIVED])
def test_capture_after_booking_cancellation_creates_one_actionable_refund(initial_status):
    space = make_space(f"late-booking-{initial_status}")
    manager = make_member(f"late-booking-user-{initial_status}", space)
    row = payment(space, manager, Payment.SubjectType.BOOKING, 1, status=initial_status)
    Booking.objects.filter(pk=row.subject_id).update(status=Booking.Status.CANCELLED)
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_session_id="cs_late_booking")
    row.refresh_from_db()

    apply_webhook_event(space, hosted_capture(row))
    apply_webhook_event(space, hosted_capture(row, "evt-commerce-second-delivery"))
    row.refresh_from_db()

    expected_status = Payment.Status.CANCELED if initial_status == Payment.Status.CANCELED else Payment.Status.PAID_ONLINE
    assert row.status == expected_status
    client = authenticated_client(manager)
    refund_list = list_url(space, "?refund_owed=true&include_late_refunds=true")
    response = client.get(refund_list)
    assert [item["id"] for item in response.data["results"]] == [row.pk]
    operation = "mark-refunded"
    if expected_status == Payment.Status.CANCELED:
        assert client.get(list_url(space, "?refund_owed=true")).data["count"] == 0
        assert client.post(action_url(space, row, operation)).status_code == 409
        operation = "mark-late-refunded"
    assert client.post(action_url(space, row, operation)).status_code == 200
    assert client.post(action_url(space, row, operation)).status_code == 200
    assert client.get(refund_list).data["count"] == 0
    assert AuditLog.objects.filter(action="payment.refunded", target_id=str(row.pk)).count() == 1


def test_regular_refund_retry_cannot_close_an_outstanding_late_capture():
    space, manager, row = native_payment("late-separate-refund")
    Payment.objects.filter(pk=row.pk).update(status=Payment.Status.PAID_OFFLINE)
    mark_refund_due(row, actor=manager, reason="booking_cancelled")
    client = authenticated_client(manager)
    url = action_url(space, row, "mark-refunded")
    apply_webhook_event(space, paid_event(row, "evt_late_separate"))
    apply_webhook_event(space, paid_event(row, "evt_late_separate_2"))
    row.refresh_from_db()
    legacy_scope = Payment.objects.filter(makerspace=space, refund_due_at__isnull=False, refunded_at__isnull=True)
    legacy_list = list_url(space, "?refund_owed=true")
    extended_list = list_url(space, "?refund_owed=true&include_late_refunds=true")
    assert list(legacy_scope.values_list("pk", flat=True)) == [row.pk]
    assert client.get(legacy_list).data["count"] == 1

    original = client.post(url)
    assert original.status_code == 200, original.data
    assert client.post(url).data["refunded_at"] == original.data["refunded_at"]
    assert client.post(f"{url}?online_receipt=true").status_code == 400
    row.refresh_from_db()
    assert row.late_refunded_at is None
    assert not legacy_scope.exists()
    assert client.get(legacy_list).data["count"] == 0
    owed = client.get(extended_list).data["results"][0]
    assert owed["refund_due_at"] == original.data["refund_due_at"]
    assert owed["refunded_at"] == original.data["refunded_at"]
    assert owed["late_refund_due_at"] is not None

    late_url = action_url(space, row, "mark-late-refunded")
    response = client.post(
        late_url, {"channel": "original_payment_method", "reference": "re_receipt_demo"}, format="json",
    )
    assert response.status_code == 200, response.data
    assert response.data["refunded_at"] == original.data["refunded_at"]
    assert response.data["late_refunded_at"] is not None
    assert client.post(late_url).data["late_refunded_at"] == response.data["late_refunded_at"]
    assert client.get(extended_list).data["count"] == 0
    row.refresh_from_db()
    assert row.late_refunded_at is not None
    closure = AuditLog.objects.get(
        action="payment.refunded", meta__capture_fingerprint=row.late_capture_fingerprint,
    )
    assert closure.meta["channel"] == "original_payment_method"
    assert closure.meta["reference"] == "re_receipt_demo"
    assert closure.meta["amount"] == "12.50"
    assert AuditLog.objects.filter(action="payment.late_refund_due", target_id=str(row.pk)).count() == 1
    legacy_audit = AuditLog.objects.get(action="payment.double_paid_refund_required", target_id=str(row.pk))
    assert legacy_audit.meta["capture_id"] == row.stripe_payment_intent_id


def test_legacy_refund_write_preserves_new_late_capture_markers():
    space, manager, row = native_payment("legacy-regular-refund-write")
    Payment.objects.filter(pk=row.pk).update(status=Payment.Status.PAID_OFFLINE)
    mark_refund_due(row, actor=manager, reason="booking_cancelled")
    apply_webhook_event(space, paid_event(row, "evt_legacy_refund_write"))
    row.refresh_from_db()
    late_snapshot = (row.late_capture_fingerprint, row.late_refund_due_at)

    # 1.0.0 writes only these two fields when settling a regular refund.
    closed_at = timezone.now()
    Payment.objects.filter(pk=row.pk).update(refunded_at=closed_at, updated_at=closed_at)
    row.refresh_from_db()
    assert row.refunded_at == closed_at
    assert (row.late_capture_fingerprint, row.late_refund_due_at) == late_snapshot
    assert row.late_refunded_at is None


@pytest.mark.parametrize("wrong", [{"amount_total": 1249}, {"currency": "inr"}, {"payment_status": None}])
def test_stripe_refuses_capture_inconsistent_with_payment_snapshot(wrong):
    space = make_space("bad-capture")
    member = make_member("bad-capture-user", space)
    row = payment(space, member, Payment.SubjectType.BOOKING, 1)
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_session_id="cs_bad_capture")
    row.refresh_from_db()
    event = hosted_capture(row)
    event["data"]["object"].update(wrong)

    assert apply_webhook_event(space, event) is None
    row.refresh_from_db()
    assert row.status == Payment.Status.PENDING
    assert AuditLog.objects.filter(action="payment.capture_mismatch").count() == int("payment_status" not in wrong)


def test_retained_raw_stripe_credentials_settle_after_incomplete_vendor_switch():
    space = make_space("historical-stripe-merchant")
    member = make_member("historical-stripe-user", space)
    merchant = configured_settings(space)
    merchant.provider = Payment.Provider.RAZORPAY
    merchant.save(update_fields=["provider"])
    row = payment(space, member, Payment.SubjectType.BOOKING, 1)
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_session_id="cs_historical_vendor")
    row.refresh_from_db()
    assert source_for_payment(row).vendor == Payment.Provider.STRIPE
    body = json.dumps(hosted_capture(row)).encode()
    response = authenticated_client(member).generic(
        "POST", reverse("stripe-webhook", args=[space.public_code]), body,
        content_type="application/json", HTTP_STRIPE_SIGNATURE=_stripe_signature(body),
    )
    assert response.status_code == 200
    row.refresh_from_db()
    assert row.status == Payment.Status.PAID_ONLINE


@pytest.mark.parametrize("connect", [False, True])
@pytest.mark.parametrize("status", [Payment.Status.PENDING, Payment.Status.CANCELED])
def test_rotating_credentials_protects_unresolved_native_payment_intents(monkeypatch, settings, connect, status):
    space, manager, row = native_payment("native-credential-liveness")
    if connect:
        settings.PLATFORM_DOMAIN_SUFFIX = ".example.test"
        platform = PlatformStripeConnectSettings.load()
        platform.stripe_connect_client_id = "ca_liveness"
        platform.set_stripe_secret_key("sk_test_before")
        platform.set_stripe_webhook_secret("whsec_before")
        platform.save()
        Payment.objects.filter(pk=row.pk).update(
            stripe_provider=Payment.StripeProvider.CONNECT, stripe_connected_account_id="acct_liveness",
        )
        credential_update, merchant = update_platform_payment_settings, platform
    else:
        credential_update, merchant = update_payment_settings, MakerspacePaymentSettings.for_makerspace(space)
    Payment.objects.filter(pk=row.pk).update(status=status)
    retrieval = Mock(return_value={"status": "succeeded"})
    monkeypatch.setattr("apps.payments.stripe_client.retrieve_payment_intent", retrieval)

    with pytest.raises(ValidationError):
        credential_update(merchant, {"stripe_webhook_secret": "whsec_rotated"}, actor=manager)
    retrieval.assert_called_once()
    merchant.refresh_from_db()
    assert merchant.get_stripe_webhook_secret() != "whsec_rotated"


def test_booking_staff_can_close_a_booking_refund_without_space_settings_access():
    space = make_space("delegated-booking-refunds")
    manager = make_member("delegated-booking-refund-manager", space)
    booker = custom_actor("delegated-booking-refunder", space, [rbac.Action.MANAGE_BOOKINGS])
    row = payment(space, manager, Payment.SubjectType.BOOKING, 1, status=Payment.Status.PAID_OFFLINE)
    mark_refund_due(row, actor=manager, reason="booking_cancelled")

    assert authenticated_client(booker).post(action_url(space, row, "mark-refunded")).status_code == 200


def test_rotation_can_proceed_after_a_late_native_capture_is_refunded(monkeypatch):
    space, manager, row = native_payment("native-refund-resolved")
    Payment.objects.filter(pk=row.pk).update(status=Payment.Status.CANCELED)
    apply_webhook_event(space, paid_event(row, "evt_native_refund_resolved"))
    response = authenticated_client(manager).post(action_url(space, row, "mark-late-refunded"))
    assert response.status_code == 200
    retrieve = Mock(side_effect=AssertionError("A refunded capture needs no credential hold"))
    monkeypatch.setattr("apps.payments.stripe_client.retrieve_payment_intent", retrieve)

    updated = update_payment_settings(
        MakerspacePaymentSettings.for_makerspace(space),
        {"stripe_webhook_secret": "whsec_resolved"}, actor=manager,
    )
    assert updated.get_stripe_webhook_secret() == "whsec_resolved"
    retrieve.assert_not_called()


def test_capture_after_waiver_and_machine_cancellation_records_the_refund():
    from apps.machines import service_workflow
    from apps.payments.reconciliation import waive
    from tests.payments.test_purged_machine_charge import machine_charge

    space = make_space("waived-machine-capture")
    manager = make_member("waived-machine-manager", space)
    row, job = machine_charge(space, manager)
    service_workflow.accept(job, manager)
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_session_id="cs_waived_machine")
    assert waive(row, manager).status == Payment.Status.WAIVED
    assert service_workflow.cancel(job, manager, reason="No longer needed").status == "cancelled"
    row.refresh_from_db()
    receipt = hosted_capture(row)
    receipt["data"]["object"]["amount_total"] = 1000

    apply_webhook_event(space, receipt)
    row.refresh_from_db()

    assert row.status == Payment.Status.PAID_ONLINE
    assert row.refund_due_at is not None
    settlement = AuditLog.objects.get(action="payment.paid_after_terminal", target_id=str(row.pk))
    assert settlement.meta["before"]["status"] == Payment.Status.WAIVED
    assert settlement.meta["after"]["status"] == Payment.Status.PAID_ONLINE
    refund = AuditLog.objects.get(action="payment.refund_due", target_id=str(row.pk))
    assert refund.meta["amount"] == "10.00" and refund.meta["currency"] == "usd"
    assert refund.meta["before"] == {"status": Payment.Status.PAID_ONLINE, "refund_due_at": None}
    assert refund.meta["after"]["refund_due_at"] == row.refund_due_at.isoformat()

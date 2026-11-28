"""Owner decision: staff cancelling someone's place emails them; self-cancel does not.

Covers the staff cancel route, member self-cancel, whole-event cancellation (one email
per live registrant, alongside -- never instead of or doubled by -- the staff alert), the
`email` module gate, the refund-owed sentence and outbound-failure safety.
"""

from decimal import Decimal

import pytest
from django.core import mail
from django.test import override_settings

from apps.events import notifications_registrant, services
from apps.events.models import EventRegistration
from apps.integrations.email_templates_registry_fablab_defaults import (
    EVENTS_REFUND_OWED_NOTE,
)
from apps.integrations.models import EmailLog, NotificationPreference
from apps.payments.reconciliation import mark_offline
from tests.events.collab_helpers import client_for, make_event, make_member, make_space, make_staff
from tests.events.test_registration_cancel_api import (
    cancel_url,
    charge_for,
    enable_event_payments,
    register,
    without,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("locmem_email"),
]


@pytest.fixture
def locmem_email():
    with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        yield


def email_space(slug):
    space = make_space(slug)
    if "email" not in space.enabled_modules:
        space.enabled_modules = [*space.enabled_modules, "email"]
        space.save(update_fields=["enabled_modules"])
    return space


def registrant_mail(address):
    return [message for message in mail.outbox if message.to == [address]]


def requester_logs():
    return EmailLog.objects.filter(stream="events", audience="requester")


@pytest.mark.parametrize("paid", [False, True])
def test_staff_cancel_emails_the_registrant_once(paid, django_capture_on_commit_callbacks):
    space = email_space(f"staff-cancel-mail-{int(paid)}")
    event = make_event(space, title="Laser induction")
    member, staff = make_member(space), make_staff(space)
    if paid:
        enable_event_payments(space)
        event.payment_amount = Decimal("15.00")
        event.save(update_fields=["payment_amount"])
    registration = register(event, member)
    if paid:
        mark_offline(charge_for(registration), staff)

    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(staff).post(
            cancel_url(space, registration, staff=True), {}, format="json"
        )

    assert response.status_code == 200 and response.data["status"] == "cancelled"
    [message] = registrant_mail(registration.email)
    assert message.subject == "Your registration for Laser induction was cancelled"
    assert "The makerspace team cancelled your registration." in message.body
    assert (EVENTS_REFUND_OWED_NOTE in message.body) is paid
    log = requester_logs().get()
    assert (log.event, log.status, log.to_email) == (
        "registration_cancelled", EmailLog.Status.SENT, registration.email,
    )


def test_member_self_cancel_sends_no_email(django_capture_on_commit_callbacks):
    space = email_space("self-cancel-mail")
    member = make_member(space)
    registration = register(make_event(space), member)

    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(member).post(cancel_url(space, registration), {}, format="json")

    assert response.status_code == 200
    assert registrant_mail(registration.email) == []
    assert not requester_logs().exists()


def test_event_cancel_emails_each_live_registrant_once_beside_the_staff_alert(
    django_capture_on_commit_callbacks,
):
    space = email_space("event-cancel-mail")
    NotificationPreference.objects.create(
        makerspace=space, feature="events", channel="email", enabled=True,
    )
    staff = make_staff(space)
    event = make_event(space, title="Open night")
    event.capacity = 1
    event.save(update_fields=["capacity"])
    first, second, third = (make_member(space, name) for name in ("first", "second", "third"))
    confirmed, waiting, gone = (register(event, member) for member in (first, second, third))
    assert waiting.status == EventRegistration.Status.WAITLISTED
    services.cancel_registration(gone, actor=third)
    mail.outbox.clear()

    with django_capture_on_commit_callbacks(execute=True):
        services.cancel(event, actor=staff)

    for registration in (confirmed, waiting):
        [message] = registrant_mail(registration.email)
        assert message.subject == "Open night has been cancelled"
    assert registrant_mail(gone.email) == []
    # The staff alert still goes to staff, and is the only other message.
    assert [message.to for message in mail.outbox if message.to == [staff.email]] == [
        [staff.email]
    ]
    assert len(mail.outbox) == 3
    assert requester_logs().filter(event="cancelled").count() == 2


def test_email_module_off_sends_nothing_but_records_the_skip(
    django_capture_on_commit_callbacks,
):
    space = email_space("cancel-mail-off")
    member, staff = make_member(space), make_staff(space)
    registration = register(make_event(space), member)
    without(space, "email")

    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(staff).post(
            cancel_url(space, registration, staff=True), {}, format="json"
        )

    assert response.status_code == 200
    assert mail.outbox == []
    assert requester_logs().get().status == EmailLog.Status.SKIPPED


@pytest.mark.parametrize("target", ["dispatch_email", "render"])
def test_a_send_failure_never_fails_the_cancellation(
    target, monkeypatch, django_capture_on_commit_callbacks,
):
    space = email_space(f"cancel-mail-fails-{target}")
    member, staff = make_member(space), make_staff(space)
    registration = register(make_event(space), member)

    def explode(*args, **kwargs):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(notifications_registrant, target, explode)
    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(staff).post(
            cancel_url(space, registration, staff=True), {}, format="json"
        )

    assert response.status_code == 200
    registration.refresh_from_db()
    assert registration.status == EventRegistration.Status.CANCELLED
    assert registrant_mail(registration.email) == []

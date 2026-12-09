"""HTTP cancellation must reach the real transactional registration/money workflow.

Ported from upstream `8491a867` (adapted to this fork's `payments.*` feature flags) plus
this fork's rules: members may cancel only before the event starts, and a SETTLED charge
is marked refund-owed rather than left reading "paid" with no record.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import resolve, reverse
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient, APIRequestFactory

from apps.audit.models import AuditLog
from apps.events import services
from apps.events.models import Event
from apps.makerspaces import origin_scope
from apps.makerspaces.models import MakerspaceMembership
from apps.payments.models import Payment
from apps.payments.reconciliation import mark_offline
from tests.events.collab_helpers import (
    client_for, collaborate, make_event, make_member, make_space, make_staff,
)
from tests.payments.test_models import configured_settings

pytestmark = pytest.mark.django_db


def cancel_url(space, registration, *, staff=False):
    if staff:
        return reverse("admin-event-registration-cancel", kwargs={"pk": registration.pk})
    return reverse(
        "member-event-registration-cancel",
        kwargs={"makerspace_id": space.pk, "pk": registration.pk},
    )


def register(event, member, **kwargs):
    return services.register(event, member=member, actor=member, staff_registration=True, **kwargs)


def enable_event_payments(space):
    space.enabled_features = ["payments.enabled", "payments.events"]
    space.save(update_fields=["enabled_features"])
    configured_settings(space)


def without(space, module):
    space.enabled_modules = [key for key in space.enabled_modules if key != module]
    space.save(update_fields=["enabled_modules"])


def charge_for(registration):
    return Payment.objects.get(
        subject_type=Payment.SubjectType.EVENT_REGISTRATION, subject_id=registration.pk,
    )


@pytest.mark.parametrize("staff", [False, True])
def test_cancel_releases_pending_charge_promotes_fifo_and_audits(staff):
    space = make_space("cancel-money")
    enable_event_payments(space)
    event = make_event(space, is_public=True)
    event.capacity, event.payment_amount = 1, Decimal("12.50")
    event.save(update_fields=["capacity", "payment_amount"])
    first, second, third = [make_member(space, name) for name in ("first", "second", "third")]
    confirmed, waiting, last = [register(event, member) for member in (first, second, third)]
    payment = charge_for(confirmed)
    assert payment.status == Payment.Status.PENDING
    actor = make_staff(space) if staff else first

    response = client_for(actor).post(cancel_url(space, confirmed, staff=staff), {}, format="json")

    assert response.status_code == 200 and response.data["status"] == "cancelled"
    for row in (confirmed, waiting, last, payment):
        row.refresh_from_db()
    assert (confirmed.status, waiting.status, last.status) == ("cancelled", "registered", "waitlisted")
    assert payment.status == Payment.Status.CANCELED and payment.refund_due_at is None
    assert charge_for(waiting).status == Payment.Status.PENDING
    log = AuditLog.objects.get(action="event.registration_cancelled")
    assert log.actor == actor and log.makerspace == space
    assert (log.target_type, log.target_id) == ("events.eventregistration", str(confirmed.pk))
    assert log.meta == {
        "registration_id": confirmed.pk,
        "event_id": event.pk,
        "old_status": "registered",
        "new_status": "cancelled",
    }
    assert AuditLog.objects.get(action="payment.canceled").actor == actor
    assert first.email not in str(log.meta)


@pytest.mark.parametrize("staff", [False, True])
def test_cancelling_a_paid_registration_marks_the_charge_refund_owed(staff):
    space = make_space("cancel-paid")
    enable_event_payments(space)
    event = make_event(space)
    event.payment_amount = Decimal("20.00")
    event.save(update_fields=["payment_amount"])
    member, desk = make_member(space), make_staff(space, "desk")
    registration = register(event, member)
    mark_offline(charge_for(registration), desk)
    actor = desk if staff else member

    first = client_for(actor).post(cancel_url(space, registration, staff=staff), {}, format="json")
    again = client_for(actor).post(cancel_url(space, registration, staff=staff), {}, format="json")

    assert first.status_code == 200 and again.status_code == 409
    payment = charge_for(registration)
    # Still paid (terminal rows are immutable) but now visibly owed back.
    assert payment.status == Payment.Status.PAID_OFFLINE
    assert payment.refund_due_at is not None and payment.refunded_at is None
    entry = AuditLog.objects.get(action="payment.refund_due")
    assert entry.actor == actor and entry.meta["reason"] == "registration_cancelled"


def test_member_cannot_cancel_after_the_event_starts_but_staff_can():
    space = make_space("cancel-started")
    member, staff = make_member(space), make_staff(space)
    event = make_event(space)
    registration = register(event, member)
    Event.objects.filter(pk=event.pk).update(starts_at=timezone.now() - timedelta(minutes=5))

    refused = client_for(member).post(cancel_url(space, registration), {}, format="json")
    allowed = client_for(staff).post(cancel_url(space, registration, staff=True), {}, format="json")

    assert refused.status_code == 409
    assert allowed.status_code == 200 and allowed.data["status"] == "cancelled"
    assert AuditLog.objects.filter(action="event.registration_cancelled").count() == 1


@pytest.mark.parametrize("staff", [False, True])
@pytest.mark.parametrize("state", ["cancelled", "rejected", "attended"])
def test_terminal_cancellation_conflicts_without_another_audit(staff, state):
    space = make_space("cancel-terminal")
    member = make_member(space)
    registration = register(make_event(space), member)
    registration.status = state
    registration.save(update_fields=["status"])
    actor = make_staff(space) if staff else member
    response = client_for(actor).post(cancel_url(space, registration, staff=staff), {}, format="json")
    assert response.status_code == 409
    assert not AuditLog.objects.filter(action="event.registration_cancelled").exists()


def test_member_cannot_cancel_someone_else_even_with_matching_email_or_wrong_space():
    space, other = make_space("cancel-own"), make_space("cancel-other")
    owner, intruder = make_member(space, "owner"), make_member(space, "intruder")
    make_member(other, user=owner)
    registration = register(make_event(space), owner)
    registration.email = intruder.email
    registration.save()
    assert client_for(intruder).post(cancel_url(space, registration), {}, format="json").status_code == 404
    assert client_for(owner).post(cancel_url(other, registration), {}, format="json").status_code == 404
    assert APIClient().post(cancel_url(space, registration), {}, format="json").status_code == 401
    assert not AuditLog.objects.filter(action="event.registration_cancelled").exists()


def test_membership_and_staff_scope_are_enforced():
    space, other = make_space("cancel-permissions"), make_space("cancel-foreign")
    member = make_member(space)
    registration = register(make_event(space), member)
    foreign_staff = make_staff(other)
    assert client_for(foreign_staff).post(cancel_url(space, registration, staff=True), {}, format="json").status_code == 404
    assert client_for(member).post(cancel_url(space, registration, staff=True), {}, format="json").status_code == 403
    MakerspaceMembership.objects.filter(user=member, makerspace=space).update(status="revoked")
    assert client_for(member).post(cancel_url(space, registration), {}, format="json").status_code == 403


@pytest.mark.parametrize("staff", [False, True])
def test_events_module_off_refuses_without_side_effects(staff):
    space = make_space("cancel-disabled")
    member = make_member(space)
    registration = register(make_event(space), member)
    actor = make_staff(space) if staff else member
    client, url = client_for(actor), cancel_url(space, registration, staff=staff)
    assert client.post(url, {"status": "cancelled"}, format="json").status_code == 400
    without(space, "events")
    assert client.post(url, {}, format="json").status_code == 400
    registration.refresh_from_db()
    assert registration.status == "registered"
    assert not AuditLog.objects.filter(action="event.registration_cancelled").exists()


def test_cancellation_service_rechecks_a_disabled_module_under_lock():
    space = make_space("cancel-locked-module")
    member = make_member(space)
    registration = register(make_event(space), member)
    without(space, "events")
    with pytest.raises(ValidationError):
        services.cancel_registration(registration, actor=member)
    registration.refresh_from_db()
    assert registration.status == "registered"


def test_collaborative_cancellation_survives_removed_collaboration_and_gates_host_module():
    host, partner = make_space("cancel-host"), make_space("cancel-partner")
    event = make_event(host)
    collaboration = collaborate(event, partner)
    member = make_member(partner)
    registration = register(event, member, via_makerspace=partner, collaborative=True)
    collaboration.delete()
    without(host, "events")
    client = client_for(member)
    assert client.post(cancel_url(partner, registration), {}, format="json").status_code == 400
    host.enabled_modules = [*host.enabled_modules, "events"]
    host.save(update_fields=["enabled_modules"])
    assert client.post(cancel_url(partner, registration), {}, format="json").status_code == 200


def test_cancel_routes_have_schemas_and_correct_origin_scope():
    space = make_space("cancel-schema")
    member = make_member(space)
    registration = register(make_event(space), member)
    for staff in (False, True):
        url = cancel_url(space, registration, staff=staff)
        request = APIRequestFactory().post(url, {}, format="json")
        request.resolver_match = match = resolve(url)
        view = match.func.view_class(**match.func.view_initkwargs)
        view.kwargs = match.kwargs
        assert origin_scope._target_makerspace_id(request, view) == space.pk
    schema = SchemaGenerator().get_schema(request=None, public=True)
    for path in (
        "/api/v1/admin/event-registrations/{id}/cancel/",
        "/api/v1/member/makerspaces/{makerspace_id}/event-registrations/{id}/cancel/",
    ):
        operation = schema["paths"][path]["post"]
        assert {"200", "400", "401", "403", "404", "409"} <= set(operation["responses"])

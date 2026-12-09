from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.events import services
from apps.events.exceptions import EventInvalidTransition
from apps.events.models import Event, EventCheckInEvent, EventRegistration
from apps.events.services_series_lifecycle import publish_series
from apps.makerspaces.models import MakerspaceMembership
from apps.payments.models import Payment
from apps.payments.recovery import CHARGE_FAILED, RELEASE_FAILED
from apps.payments.recovery_retry import retry_followup
from tests.events.checkin_helpers import client_for, make_event, make_member, make_space, make_staff, register
from tests.events.test_event_checkin_offline import enable_offline, roster_url, sync_url
from tests.events.test_event_series import create_daily_series
from tests.payments.test_track3_booking_event_charging import enable_payments, published_event


pytestmark = pytest.mark.django_db


def test_draft_creation_retries_by_actor_and_key_and_records_initial_policy():
    space = make_space()
    staff = make_staff(space)
    starts = timezone.now() + timedelta(days=1)
    params = {
        "makerspace": space, "actor": staff, "title": "Draft workshop", "description": "",
        "starts_at": starts, "ends_at": starts + timedelta(hours=1), "location": "",
        "capacity": 8, "is_public": True, "payment_amount": 15, "registration_requires_approval": True,
        "idempotency_key": "private-retry-key",
    }
    event = services.create_event(**params)
    assert services.create_event(**params).pk == event.pk
    with pytest.raises(EventInvalidTransition, match="different draft"):
        services.create_event(**{**params, "capacity": 9})
    audit = AuditLog.objects.get(action="event.created", target_id=str(event.pk))
    assert audit.meta["after"]["capacity"] == 8
    assert audit.meta["after"]["payment_amount"] == "15"
    assert audit.meta["after"]["registration_requires_approval"] is True
    assert "private-retry-key" not in str(audit.meta)


def test_publish_series_audits_each_published_occurrence_and_calendar_version():
    space = make_space("series-publish-audit")
    actor = make_staff(space)
    series, _ = create_daily_series(space, actor)
    _, count = publish_series(series, actor=actor)
    rows = Event.objects.filter(series=series, status=Event.Status.PUBLISHED)
    entries = AuditLog.objects.filter(action="event.published", meta__series_id=series.pk)
    assert count == rows.count() > 0
    assert set(entries.values_list("target_id", flat=True)) == {str(row.pk) for row in rows}
    for entry in entries:
        assert entry.meta["old_status"] == Event.Status.DRAFT
        assert entry.meta["new_status"] == Event.Status.PUBLISHED
        assert entry.meta["after"]["calendar_sequence"] == entry.meta["before"]["calendar_sequence"] + 1


def test_public_duplicate_by_email_cannot_reveal_waitlist_or_rejection_status():
    space = make_space()
    member = make_member(space)
    event = make_event(space)
    guest = register(event, email=member.email, status=EventRegistration.Status.WAITLISTED)
    url = reverse("public-event-register", args=[space.slug, event.public_token])

    client = client_for(member)
    result = client.post(url, {}, format="json")
    assert result.status_code == 201 and result.data == {"status": EventRegistration.Status.REGISTERED}
    EventRegistration.objects.filter(pk=guest.pk).update(status=EventRegistration.Status.REJECTED)
    result = client.post(url, {}, format="json")
    assert result.status_code == 201 and result.data == {"status": EventRegistration.Status.REGISTERED}
    assert EventRegistration.objects.filter(event=event).count() == 1


def test_owned_attended_registration_retry_remains_within_public_response_schema():
    space = make_space()
    member = make_member(space)
    event = make_event(space)
    register(event, member, status=EventRegistration.Status.ATTENDED)
    url = reverse("public-event-register", args=[space.slug, event.public_token])

    result = client_for(member).post(url, {}, format="json")
    assert result.status_code == 201 and result.data == {"status": EventRegistration.Status.REGISTERED}
    assert EventRegistration.objects.filter(event=event).count() == 1


@pytest.mark.parametrize("staff_registration", [False, True])
def test_registration_boundary_rechecks_eligibility_after_membership_changes(staff_registration):
    from rest_framework.exceptions import NotFound
    from apps.presence.guard import MemberPresenceRequired

    space = make_space()
    staff, member = make_staff(space), make_member(space)
    event = make_event(space)
    MakerspaceMembership.objects.filter(makerspace=space, user=member).update(status="revoked")

    with pytest.raises(NotFound if staff_registration else MemberPresenceRequired):
        services.register(
            event, member=member, actor=staff if staff_registration else member,
            staff_registration=staff_registration, require_member_eligibility=True,
        )
    assert not EventRegistration.objects.filter(event=event).exists()


@pytest.mark.parametrize("operation", ["update_event", "cancel", "approve_registration", "correct_attendance", "mark_attended"])
def test_event_writers_recheck_module_under_existing_lock(operation):
    space = make_space()
    staff = make_staff(space)
    event = make_event(space, registration_requires_approval=True)
    state = {
        "approve_registration": EventRegistration.Status.PENDING_APPROVAL,
        "correct_attendance": EventRegistration.Status.ATTENDED,
    }.get(operation, EventRegistration.Status.REGISTERED)
    row = register(event, make_member(space), status=state)
    space.enabled_modules = [key for key in space.enabled_modules if key != "events"]
    space.save(update_fields=["enabled_modules"])

    target = event if operation in {"update_event", "cancel"} else row
    with pytest.raises(ValidationError, match="events is disabled"):
        getattr(services, operation)(target, actor=staff)


def test_promotion_and_attendance_correction_record_status_and_latest_checkin():
    space = make_space()
    staff = make_staff(space)
    event = make_event(space, capacity=1, payment_amount="1.00")
    register(event, make_member(space, "existing"))
    waiting = register(event, make_member(space, "waiter"), status=EventRegistration.Status.WAITLISTED)

    services.update_event(event, actor=staff, capacity=2, payment_amount="2.00")
    price = AuditLog.objects.get(action="event.updated", target_id=str(event.pk))
    assert (price.meta["old_payment_amount"], price.meta["new_payment_amount"]) == ("1.00", "2.00")
    promoted = AuditLog.objects.get(action="event.registration_promoted", target_id=str(waiting.pk))
    assert (promoted.meta["old_status"], promoted.meta["new_status"]) == ("waitlisted", "registered")

    waiting.refresh_from_db()
    sequence = waiting.calendar_sequence
    attended = services.mark_attended(waiting, actor=staff)
    assert attended.calendar_sequence == sequence + 1
    corrected, _ = services.correct_attendance(attended, actor=staff)
    assert corrected.calendar_sequence == sequence + 2
    audit = AuditLog.objects.get(action="event.registration_attendance_corrected", target_id=str(waiting.pk))
    assert audit.meta["check_in_event_id"] == EventCheckInEvent.objects.get(registration=waiting).pk
    assert (audit.meta["old_status"], audit.meta["new_status"]) == ("attended", "registered")


def test_failed_event_charge_and_release_are_recoverable_from_the_domain_audit():
    space = make_space()
    enable_payments(space, "events")
    staff, member = make_staff(space), make_member(space)
    event = published_event(space, staff)
    with patch("apps.events.service_payments.create_payment", side_effect=RuntimeError("charge unavailable")):
        registration = services.register(event, member=member, actor=member)
    failure = AuditLog.objects.get(action=CHARGE_FAILED, target_id=str(registration.pk), makerspace=space)
    assert registration.status == EventRegistration.Status.REGISTERED
    assert not Payment.objects.filter(makerspace=space).exists()

    payment_id = retry_followup(failure.pk)
    assert str(retry_followup(failure.pk)) == str(payment_id)
    with patch("apps.payments.recovery.release_for_cancelled_subject", side_effect=RuntimeError("release unavailable")):
        assert services.cancel_registration(registration, actor=staff).status == EventRegistration.Status.CANCELLED
    failure = AuditLog.objects.get(action=RELEASE_FAILED, target_id=str(registration.pk), makerspace=space)
    assert str(retry_followup(failure.pk)) == str(payment_id)
    assert Payment.objects.get(pk=payment_id).status == Payment.Status.CANCELED


def test_offline_conflict_survives_attendance_correction_and_other_items_apply():
    space = make_space()
    enable_offline(space)
    staff = make_staff(space)
    event = make_event(space)
    attended = services.mark_attended(register(event, make_member(space, "attended")), actor=staff)
    fresh = register(event, make_member(space, "fresh"))
    client = client_for(staff)
    lease = client.get(roster_url(event)).data["lease_token"]
    operations = [
        {
            "operation_id": str(uuid4()), "checkin_token": str(row.checkin_token),
            "reported_occurred_at": timezone.now().isoformat(),
        }
        for row in (attended, fresh)
    ]
    payload = {"lease_token": lease, "operations": operations}
    first = client.post(sync_url(event), payload, format="json")
    assert [item["outcome"] for item in first.data["results"]] == ["already_attended", "applied"]
    services.correct_attendance(attended, actor=staff)

    replay = client.post(sync_url(event), payload, format="json")
    assert [item["outcome"] for item in replay.data["results"]] == ["already_attended", "duplicate_operation"]
    assert EventCheckInEvent.objects.filter(registration=attended).count() == 1


def test_offline_lease_refuses_preissue_scan_and_window_changed_by_rescheduling():
    space = make_space()
    enable_offline(space)
    staff = make_staff(space)
    event = make_event(space)
    row = register(event, make_member(space))
    client = client_for(staff)
    lease = client.get(roster_url(event)).data["lease_token"]
    payload = {
        "lease_token": lease,
        "operations": [{
            "operation_id": str(uuid4()), "checkin_token": str(row.checkin_token),
            "reported_occurred_at": (timezone.now() - timedelta(minutes=15)).isoformat(),
        }],
    }
    first = client.post(sync_url(event), payload, format="json")
    assert first.data["results"][0]["outcome"] == "outside_window"
    services.update_event(
        event, actor=staff, starts_at=event.starts_at + timedelta(minutes=25),
        ends_at=event.ends_at + timedelta(minutes=25),
    )
    assert client.post(sync_url(event), payload, format="json").status_code == 410
    assert not EventCheckInEvent.objects.filter(registration=row).exists()


def test_unrelated_integrity_error_is_not_accepted_as_a_duplicate(monkeypatch):
    from django.db import IntegrityError
    from apps.events import services_checkin_sync

    space = make_space()
    enable_offline(space)
    staff = make_staff(space)
    event = make_event(space)
    first = register(event, make_member(space, "integrity-first"))
    second = register(event, make_member(space, "integrity-second"))
    client = client_for(staff)
    lease = client.get(roster_url(event)).data["lease_token"]
    operations = [
        {"operation_id": str(uuid4()), "checkin_token": str(row.checkin_token),
         "reported_occurred_at": timezone.now().isoformat()}
        for row in (first, second)
    ]
    original = services_checkin_sync.mark_attended_with_event

    def mark(row, **kwargs):
        if row.pk == second.pk:
            raise IntegrityError("unrelated failure")
        return original(row, **kwargs)

    monkeypatch.setattr(services_checkin_sync, "mark_attended_with_event", mark)
    with pytest.raises(IntegrityError, match="unrelated failure"):
        client.post(sync_url(event), {"lease_token": lease, "operations": operations}, format="json")
    assert not EventCheckInEvent.objects.filter(event=event).exists()


def test_roster_safe_method_respects_source_gate(monkeypatch):
    from apps.events.services_checkin_roster import issue_roster
    from apps.tenant_migration.gate_errors import SourceMigrationGateClosed

    space = make_space()
    enable_offline(space)
    actor = make_staff(space)
    event = make_event(space)

    def refuse(makerspace_id):
        assert makerspace_id == space.pk
        raise SourceMigrationGateClosed("Frozen source")

    monkeypatch.setattr("apps.events.services_checkin_roster.assert_write_allowed", refuse)
    with pytest.raises(SourceMigrationGateClosed, match="Frozen source"):
        issue_roster(event, actor=actor, kind="staff")
    assert not AuditLog.objects.filter(action="event.checkin_roster_downloaded", makerspace=space).exists()


def test_sync_can_refuse_changed_authority_without_partial_batch(monkeypatch):
    from unittest.mock import Mock

    space = make_space()
    enable_offline(space)
    staff = make_staff(space)
    event = make_event(space)
    row = register(event, make_member(space))
    client = client_for(staff)
    lease = client.get(roster_url(event)).data["lease_token"]
    monkeypatch.setattr(
        "apps.events.services_checkin_sync.can_manage_event", Mock(side_effect=(True, False)),
    )
    response = client.post(sync_url(event), {
        "lease_token": lease,
        "operations": [{
            "operation_id": str(uuid4()), "checkin_token": str(row.checkin_token),
            "reported_occurred_at": timezone.now().isoformat(),
        }],
    }, format="json")
    assert response.status_code == 403
    assert not EventCheckInEvent.objects.filter(event=event).exists()
    assert not AuditLog.objects.filter(action="event.checkin_sync_processed", target_id=str(event.pk)).exists()

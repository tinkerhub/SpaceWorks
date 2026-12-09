from unittest.mock import Mock

import pytest

from apps.audit.models import AuditLog
from apps.integrations import dispatch, services, tasks
from apps.integrations.models import DailyEmailCounter, EmailLog
from tests.return_helpers import authenticated_client, make_member, make_space


@pytest.mark.django_db
def test_telegram_diagnostic_audits_outcome_without_message(monkeypatch):
    space = make_space("telegram-diagnostic-audit")
    actor = make_member("telegram-diagnostic-auditor", space)
    monkeypatch.setattr("apps.integrations.views.send_message", Mock(return_value=False))
    response = authenticated_client(actor).post(
        "/api/v1/integrations/telegram/test-alert",
        {"makerspace_id": space.pk, "message": "Private diagnostic text"}, format="json",
    )
    assert response.status_code == 200
    entry = AuditLog.objects.get(action="telegram.test_alert", makerspace=space)
    assert entry.actor_id == actor.pk
    assert entry.meta == {"delivered": False, "reason": "not_configured"}


@pytest.fixture
def managed_email(monkeypatch):
    space = make_space("email-quota-atomic")
    monkeypatch.setattr("apps.makerspaces.domain_verification.is_self_host", lambda: False)
    monkeypatch.setattr("apps.makerspaces.limits.resource_limit", lambda *_: 1)
    return space


def send_email(space):
    return dispatch.dispatch_email(
        makerspace=space, to_email="member@example.test", subject="Subject", text_body="Stored body",
    )


@pytest.mark.django_db
def test_outbox_insert_failure_rolls_back_quota_and_outcome_can_be_seen(
    managed_email, monkeypatch, django_capture_on_commit_callbacks,
):
    manager = EmailLog.objects
    create = manager.create

    def fail_pending(**values):
        if values.get("status") is None:
            raise RuntimeError("outbox creation failed")
        return create(**values)

    monkeypatch.setattr(manager, "create", fail_pending)
    enqueue = Mock()
    monkeypatch.setattr(tasks.deliver_email_task, "delay", enqueue)
    with django_capture_on_commit_callbacks(execute=True):
        log = send_email(managed_email)
    assert log.status == EmailLog.Status.SKIPPED
    assert log.error == "daily_email_quota_unavailable"
    assert not DailyEmailCounter.objects.filter(makerspace=managed_email).exists()
    assert not AuditLog.objects.filter(action="email.quota_reserved").exists()
    enqueue.assert_not_called()


@pytest.mark.django_db
def test_lost_broker_ack_preserves_worker_claim_and_audits_quota(
    managed_email, monkeypatch, django_capture_on_commit_callbacks,
):
    def publish(log_id):
        EmailLog.objects.filter(pk=log_id).update(status=EmailLog.Status.SENDING)
        raise RuntimeError("broker acknowledgement unavailable")

    monkeypatch.setattr(tasks.deliver_email_task, "delay", publish)
    with django_capture_on_commit_callbacks(execute=True):
        log = send_email(managed_email)
    log.refresh_from_db()
    assert log.status == EmailLog.Status.SENDING
    entry = AuditLog.objects.get(action="email.quota_reserved")
    assert (entry.meta["before"], entry.meta["after"], entry.meta["email_log_id"]) == (0, 1, log.pk)


@pytest.mark.django_db
def test_retry_audit_records_previous_status_and_attempt():
    space = make_space("email-retry-audit")
    actor = make_member("email-retry-audit-manager", space)
    log = EmailLog.objects.create(
        makerspace=space, status=EmailLog.Status.FAILED, attempts=2,
        to_email="member@example.test", subject="Subject", text_body="Stored body",
    )
    services.retry_email_log(actor, log)
    entry = AuditLog.objects.get(action="email.retried", target_id=str(log.pk))
    assert entry.actor_id == actor.pk
    assert entry.meta["before"] == EmailLog.Status.FAILED
    assert entry.meta["after"] == EmailLog.Status.PENDING
    assert entry.meta["next_attempt"] == 3


@pytest.mark.django_db
def test_email_log_retry_eligibility_and_response_use_committed_status():
    space = make_space("retry-eligibility")
    actor = make_member("retry-eligibility-manager", space)
    common = {"makerspace": space, "to_email": "member@example.test", "subject": "Subject"}
    sending = EmailLog.objects.create(**common, status=EmailLog.Status.SENDING, text_body="Body")
    empty = EmailLog.objects.create(**common, status=EmailLog.Status.FAILED)
    failed = EmailLog.objects.create(**common, status=EmailLog.Status.FAILED, text_body="Body")
    denied = EmailLog.objects.create(
        **common, status=EmailLog.Status.FAILED, error="daily_email_limit_reached", text_body="Body",
    )
    path = f"/api/v1/admin/makerspace/{space.pk}/email-logs"
    client = authenticated_client(actor)

    response = client.get(path)
    assert response.status_code == 200
    by_id = {row["id"]: row for row in response.data["results"]}
    assert by_id[sending.pk]["retryable"] is False
    assert by_id[empty.pk]["retryable"] is False
    assert by_id[denied.pk]["retryable"] is False
    assert "daily limit" in by_id[denied.pk]["retry_block_reason"]
    assert "no stored content" in by_id[empty.pk]["retry_block_reason"]
    assert by_id[failed.pk]["retryable"] is True

    response = client.post(f"{path}/{failed.pk}/retry")
    assert response.status_code == 200
    assert response.data["status"] == EmailLog.Status.PENDING
    assert response.data["retryable"] is False

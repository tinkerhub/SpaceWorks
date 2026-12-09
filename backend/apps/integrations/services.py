from django.db import transaction

from apps.audit import services as audit
from apps.integrations.dispatch import _enqueue
from apps.integrations.email_delivery_policy import email_quota_denied
from apps.integrations.models import EmailLog
from apps.integrations.smtp_validation import sending_claim_is_stale


class EmailRetryError(Exception):
    pass


def email_retry_block_reason(log):
    if email_quota_denied(log):
        return "Emails refused by the daily limit cannot be retried."
    if log.status == EmailLog.Status.SENDING and not sending_claim_is_stale(log):
        return "This email is still sending; only stalled sends can be retried."
    if log.status not in (EmailLog.Status.FAILED, EmailLog.Status.SENDING):
        return "Only failed or stalled emails can be retried."
    if not log.text_body and not log.html_body:
        return "This email cannot be retried (no stored content)."
    return None


def retry_email_log(actor, log):
    # Transport failures retain their quota reservation. A SENDING row is an in-flight claim
    # (must NOT be retried — that would double-deliver), but a STALE claim means the
    # worker died after claiming and before committing the result, leaving it stuck
    # forever — surface that in the Retry path so it stays recoverable without a DB fix.
    from apps.encryption.write_fence import assert_mapped_write_allowed

    with transaction.atomic():
        assert_mapped_write_allowed(log.makerspace_id)
        locked = EmailLog.objects.select_for_update().get(pk=log.pk)
        reason = email_retry_block_reason(locked)
        if reason:
            raise EmailRetryError(reason)
        previous = locked.status
        previous_claimed_at = locked.updated_at.isoformat() if previous == EmailLog.Status.SENDING else None
        locked.status = EmailLog.Status.PENDING
        locked.error = ""
        locked.save(update_fields=["status", "error", "updated_at"])
        audit.record(
            actor,
            "email.retried",
            makerspace=locked.makerspace,
            target=locked,
            meta={
                "email_log_id": locked.pk, "event": locked.event, "stream": locked.stream,
                "before": previous, "after": locked.status, "next_attempt": locked.attempts + 1,
                "previous_delivery_uncertain": previous == EmailLog.Status.SENDING,
                "previous_claimed_at": previous_claimed_at,
            },
        )
        transaction.on_commit(lambda: _enqueue(locked.pk))
        return locked

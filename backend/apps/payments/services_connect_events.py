"""Apply signed Stripe Connect account lifecycle events."""

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.makerspaces.servability import is_servable
from apps.payments.models import MakerspacePaymentSettings
from apps.payments.services_webhooks import _record_once


def apply_account_event(event_id, event_type, account_id, *, event_created):
    from apps.payments.connect import account_status_snapshot, refresh_connected_account, restrict_account_status
    from apps.payments.stripe_client import PaymentsUnavailable

    with transaction.atomic():
        merchant = (
            MakerspacePaymentSettings.objects.select_for_update(of=("self",))
            .select_related("makerspace")
            .filter(connect_account_id=account_id)
            .first()
        )
        if merchant is None:
            return None
        if not is_servable(merchant.makerspace, allow_archived=True) or not _record_once(merchant.makerspace, event_id):
            return None
        before = account_status_snapshot(merchant)
        if event_type == "account.application.deauthorized" and _event_is_stale(
            event_created, merchant.connect_account_assigned_at
        ):
            action = "payments.connect_deauthorization_ignored"
        elif event_type == "account.application.deauthorized":
            merchant.connect_status = MakerspacePaymentSettings.ConnectStatus.DISCONNECTED
            merchant.connect_charges_enabled = False
            merchant.connect_payouts_enabled = False
            merchant.connect_status_updated_at = timezone.now()
            merchant.save(
                update_fields=[
                    "connect_status",
                    "connect_charges_enabled",
                    "connect_payouts_enabled",
                    "connect_status_updated_at",
                ]
            )
            action = "payments.connect_deauthorized"
        elif (
            merchant.connect_status
            == MakerspacePaymentSettings.ConnectStatus.DISCONNECTED
        ):
            # Deauthorization is terminal locally. A delayed account.updated event
            # cannot reconnect the account, even if its payload predates deauth.
            action = "payments.connect_status_update_ignored"
        else:
            try:
                refresh_connected_account(merchant)
            except PaymentsUnavailable:
                restrict_account_status(merchant)
            action = "payments.connect_status_updated"
        audit.record(
            None,
            action,
            makerspace=merchant.makerspace,
            target=merchant,
            meta={"stripe_event_id": event_id, "before": before, "after": account_status_snapshot(merchant)},
        )
        return merchant


def _event_is_stale(event_created, account_assigned_at):
    if isinstance(event_created, bool) or not isinstance(event_created, (int, float)):
        return True
    if account_assigned_at is None:
        return False
    # Stripe event.created has whole-second precision. Treat events in the
    # assignment second as current so a later microsecond status refresh cannot
    # hide a legitimate deauthorization.
    return event_created < int(account_assigned_at.timestamp())

from datetime import timedelta

import pytest
from django.contrib import admin
from django.db import connection, transaction
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.makerspaces.models import Makerspace
from apps.presence import services
from apps.presence.guard import MemberPresenceRequired
from apps.presence.models import PresenceSession
from tests.accounts.claim_helpers_p7 import redeemed_claim, start_claim_presence
from tests.box_parent_safety.pg_helpers import blocked_by, maker_lock, workers
from tests.presence.test_presence_m3 import member

pytestmark = pytest.mark.django_db


def test_start_reads_live_standing_and_feature_before_creating_presence():
    space = Makerspace.objects.create(name="Fresh presence", slug="presence-fresh")
    user, _ = member(space)
    User.objects.filter(pk=user.pk).update(access_status=User.AccessStatus.SUSPENDED)
    with pytest.raises(MemberPresenceRequired):
        services.start_session(user, space, 60)
    User.objects.filter(pk=user.pk).update(access_status=User.AccessStatus.ACTIVE)
    Makerspace.objects.filter(pk=space.pk).update(enabled_modules=[], enabled_features=[])
    with pytest.raises(ValidationError):
        services.start_session(user, space, 60)
    assert not PresenceSession.objects.filter(member=user).exists()


def test_start_locks_makerspace_before_membership_and_audits_supersession():
    space = Makerspace.objects.create(name="Presence locks", slug="presence-locks")
    user, _ = member(space)
    locked = []

    def capture(execute, sql, params, many, context):
        if "FOR UPDATE" in sql or "FOR NO KEY UPDATE" in sql:
            locked.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture):
        first = services.start_session(user, space, 60)
    maker = next(i for i, sql in enumerate(locked) if 'FROM "makerspaces_makerspace"' in sql)
    account = next(i for i, sql in enumerate(locked) if 'FROM "accounts_user"' in sql)
    membership = next(i for i, sql in enumerate(locked) if 'FROM "makerspaces_makerspacemembership"' in sql)
    assert maker < account < membership

    services.start_session(user, space, 120)
    entry = AuditLog.objects.get(action="presence.superseded", target_id=str(first.pk))
    assert entry.actor_id == user.pk and entry.makerspace_id == space.pk
    assert entry.meta["before"]["ended_at"] is None
    assert entry.meta["after"]["end_reason"] == "superseded"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("operation", ["start", "end"])
def test_presence_waits_for_checkout_makerspace_before_locking_user(operation):
    space = Makerspace.objects.create(name="Presence checkout", slug="presence-checkout-locks")
    user, _ = member(space)
    if operation == "end":
        services.start_session(user, space, 60)

    def checkout_locks():
        # Member checkout takes these two row locks in this order.
        with transaction.atomic():
            Makerspace.objects.select_for_update(no_key=True).get(pk=space.pk)
            User.objects.select_for_update(no_key=True).get(pk=user.pk)

    def write_presence():
        if operation == "start":
            return services.start_session(user, space, 60)
        return services.end_session(user, space)

    with workers() as start:
        checkout = start(checkout_locks, pause=maker_lock)
        checkout.paused()
        presence = start(write_presence)
        blocked_by(presence, checkout.pid)
        assert not any(
            'FROM "accounts_user"' in row.sql and " FOR " in row.sql
            for row in presence.statements
        )
        checkout.finish()
        session = presence.finish()

    assert (session.ended_at is None) == (operation == "start")


def test_capped_claim_retry_reuses_row_and_ordinary_checkout_ends_both(settings):
    settings.MEMBER_CLAIM_SESSION_TTL_SECONDS = 10 * 60
    settings.CORS_ALLOWED_ORIGINS = ["http://localhost:5000"]
    harness = redeemed_claim("round-two-cap")
    ordinary = services.start_session(harness.member, harness.space, 60)
    claimed = start_claim_presence(harness, 60)
    assert claimed.expires_at - claimed.started_at < timedelta(minutes=60)
    assert start_claim_presence(harness, 60).pk == claimed.pk

    services.end_session(harness.member, harness.space)
    assert services.current_session(harness.member, harness.space) is None
    for session in (ordinary, claimed):
        session.refresh_from_db()
        assert session.ended_at <= timezone.now()
        assert session.end_reason == PresenceSession.EndReason.USER_ENDED
        assert AuditLog.objects.filter(action="presence.ended", target_id=str(session.pk)).exists()


def test_presence_admin_disables_single_and_bulk_history_delete():
    request = RequestFactory().post("/control/presence/presencesession/")
    request.user = User.objects.create_superuser(username="presence-admin", password="test-admin-password")
    editor = admin.site._registry[PresenceSession]
    assert editor.has_delete_permission(request, PresenceSession()) is False
    assert "delete_selected" not in editor.get_actions(request)


def test_presence_current_exposes_own_return_access_when_new_checkout_is_disabled():
    space = Makerspace.objects.create(
        name="Outstanding loan", slug="presence-return-access", enabled_features=[],
    )
    borrower, membership = member(space, "outstanding-borrower")
    other, _ = member(space, "other-borrower")
    checkout = HardwareRequest.objects.create(
        makerspace=space, requester=borrower, requester_username=borrower.username,
        status=HardwareRequest.Status.ISSUED,
    )
    loan = PublicToolLoan.objects.create(
        makerspace=space, requester=borrower, request=checkout,
        target_type="product", target_id=1, target_label="Scope",
    )
    route = f"/api/v1/public/{space.slug}/presence-sessions/current"
    client = APIClient()
    client.force_authenticate(borrower)
    assert client.get(route).data == {"active": False, "session": None, "can_return_tools": True}
    borrower.access_status = User.AccessStatus.RESTRICTED
    borrower.save(update_fields=["access_status"])
    assert client.get(route).data["can_return_tools"] is True

    client.force_authenticate(other)
    assert client.get(route).data["can_return_tools"] is False
    client.force_authenticate(borrower)
    membership.status = "revoked"
    membership.save(update_fields=["status"])
    assert client.get(route).data["can_return_tools"] is False
    membership.status = "active"
    membership.save(update_fields=["status"])
    PublicToolLoan.objects.filter(pk=loan.pk).update(status=PublicToolLoan.Status.RETURNED)
    assert client.get(route).data["can_return_tools"] is False

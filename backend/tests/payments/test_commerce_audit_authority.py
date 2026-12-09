from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock

import pytest

from apps.accounts import rbac
from apps.audit.models import AuditLog
from apps.makerspaces.models import MakerspaceMembership
from apps.organizations.models import Organization, OrganizationMakerspace, OrganizationMembership
from apps.payments.models import MakerspacePaymentSettings, Payment, PlatformStripeConnectSettings
from tests.payments.test_reconciliation import action_url, payment
from tests.return_helpers import authenticated_client, make_member, make_space, make_user


pytestmark = pytest.mark.django_db


def linked_actor(space, action):
    actor = make_user("org-only-payment-manager", access_status="active")
    org = Organization.objects.create(slug="payments-org-authority", name="Payment organization")
    link = OrganizationMakerspace.objects.create(
        organization=org, makerspace=space, relationship=OrganizationMakerspace.Relationship.MANAGER,
    )
    membership = OrganizationMembership.objects.create(
        organization=org, user=actor, granted_actions=[action],
    )
    return actor, link, membership


def test_organization_payment_scope_is_revalidated_and_excludes_hard_hidden_spaces():
    space = make_space("org-payment-scope")
    manager = make_member("org-payment-owner", space)
    actor, _link, grant = linked_actor(space, rbac.Action.MANAGE_BOOKINGS)
    first = payment(space, manager, Payment.SubjectType.BOOKING, 1)
    second = payment(space, manager, Payment.SubjectType.BOOKING, 2)
    client = authenticated_client(actor)

    assert client.post(action_url(space, first, "mark-offline")).status_code == 200
    space.superadmin_access_enabled = False
    space.save(update_fields=["superadmin_access_enabled"])
    assert client.post(action_url(space, second, "mark-offline")).status_code in (403, 404)
    space.superadmin_access_enabled = True
    space.save(update_fields=["superadmin_access_enabled"])
    grant.granted_actions = []
    grant.save(update_fields=["granted_actions"])
    assert client.post(action_url(space, second, "mark-offline")).status_code in (403, 404)
    second.refresh_from_db()
    assert second.status == Payment.Status.PENDING
    entry = AuditLog.objects.get(action="payment.paid_offline", target_id=str(first.pk))
    assert entry.meta["before"]["status"] == Payment.Status.PENDING
    assert entry.meta["after"]["status"] == Payment.Status.PAID_OFFLINE


def test_org_only_manager_completes_connect_mapping_and_status_audit(settings, monkeypatch):
    settings.PLATFORM_DOMAIN_SUFFIX = ".managed.test"
    settings.STRIPE_CONNECT_REDIRECT_URI = "https://api.managed.test/api/v1/payments/connect/callback"
    platform = PlatformStripeConnectSettings.load()
    platform.set_stripe_secret_key("sk_test_platform")
    platform.set_stripe_webhook_secret("whsec_platform")
    platform.stripe_connect_client_id = "ca_platform"
    platform.save()
    space = make_space("org-connect-onboarding")
    actor, _link, _grant = linked_actor(space, rbac.Action.MANAGE_MAKERSPACE)
    assert not MakerspaceMembership.objects.filter(makerspace=space, user=actor).exists()

    client = authenticated_client(actor)
    onboard = client.post(f"/api/v1/admin/makerspace/{space.pk}/payment-settings/connect/onboard", HTTP_HOST="localhost")
    assert onboard.status_code == 200
    raw_state = parse_qs(urlparse(onboard.data["authorize_url"]).query)["state"][0]
    account_id = "acct_CommerceOrg"
    deauthorize = Mock()
    monkeypatch.setattr("apps.payments.views_connect.deauthorize_account", deauthorize)
    monkeypatch.setattr("apps.payments.views_connect.exchange_oauth_code", lambda _: account_id)
    monkeypatch.setattr("apps.payments.views_connect.fetch_account", lambda _: {
        "charges_enabled": True, "payouts_enabled": True, "details_submitted": True,
    })

    callback = client.get("/api/v1/payments/connect/callback", {"state": raw_state, "code": "ac_demo"}, HTTP_HOST="localhost")
    assert callback.status_code == 302
    assert parse_qs(urlparse(callback["Location"]).query)["stripe_connect"] == ["success"]
    deauthorize.assert_not_called()
    merchant = MakerspacePaymentSettings.objects.get(makerspace=space)
    assert merchant.connect_account_id == account_id and merchant.connect_charges_enabled
    entry = AuditLog.objects.get(
        action="payments.connect_status_refreshed", makerspace=space,
        target_type="payments.makerspacepaymentsettings", target_id=str(merchant.pk),
    )
    assert entry.actor == actor
    assert entry.meta["before"]["charges_enabled"] is False
    assert entry.meta["after"]["charges_enabled"] is True

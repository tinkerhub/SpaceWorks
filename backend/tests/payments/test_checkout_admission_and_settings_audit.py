from unittest.mock import Mock

import pytest
from django.urls import reverse

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.makerspaces.models import MakerspaceMembership
from apps.payments.models import MakerspacePaymentSettings, Payment, PlatformStripeConnectSettings
from apps.payments.services import create_checkout_url
from tests.payments.test_models import configured_settings
from tests.payments.test_reconciliation import payment
from tests.return_helpers import authenticated_client, make_member, make_space


pytestmark = pytest.mark.django_db


def test_member_checkout_service_applies_owner_and_route_scope(monkeypatch):
    space = make_space("checkout-scope")
    foreign = make_space("checkout-scope-foreign")
    owner = make_member("checkout-scope-owner", space)
    other = make_member("checkout-scope-other", space)
    row = payment(space, owner, Payment.SubjectType.BOOKING, 1)
    provider = Mock(side_effect=AssertionError("Out-of-scope checkout reached the provider"))
    monkeypatch.setattr("apps.payments.stripe_client.create_checkout_session", provider)

    assert create_checkout_url(row.pk, actor=owner, member_makerspace_id=foreign.pk) == ""
    assert create_checkout_url(row.pk, actor=other, member_makerspace_id=space.pk) == ""
    provider.assert_not_called()


def test_saved_checkout_accepts_the_owners_host_and_routing_spaces():
    home = make_space("checkout-collaboration-home")
    host = make_space("checkout-collaboration-host")
    unrelated = make_space("checkout-collaboration-unrelated")
    member = make_member("checkout-collaboration-payer", home)
    row = payment(host, member, Payment.SubjectType.EVENT_REGISTRATION, 1)
    link = "https://checkout.example.test/routed"
    Payment.objects.filter(pk=row.pk).update(via_makerspace=home, checkout_url=link)
    client = authenticated_client(member)

    def checkout(space):
        return client.post(f"/api/v1/member/makerspaces/{space.pk}/payments/{row.pk}/checkout")

    assert checkout(home).data["checkout_url"] == link
    assert checkout(host).data["checkout_url"] == link
    assert checkout(unrelated).status_code == 404


def test_pending_debt_stays_payable_after_membership_is_revoked(monkeypatch):
    space = make_space("checkout-revoked-member")
    member = make_member("checkout-former-payer", space)
    other = make_member("checkout-other-payer", space)
    row = payment(space, member, Payment.SubjectType.BOOKING, 1)
    configured_settings(space)
    link = "https://checkout.stripe.test/previously-created"
    Payment.objects.filter(pk=row.pk).update(stripe_checkout_url=link)
    MakerspaceMembership.objects.filter(makerspace=space, user=member).update(status="revoked")
    new_link = "https://checkout.stripe.test/created-after-revocation"
    provider = Mock(return_value={"id": "cs_existing_debt", "url": new_link})
    monkeypatch.setattr("apps.payments.stripe_client.create_checkout_session", provider)
    path = f"/api/v1/member/makerspaces/{space.pk}/payments/{row.pk}/checkout"

    result = authenticated_client(member).post(path)
    assert result.status_code == 200, result.data
    assert result.data == {"checkout_url": link}
    assert authenticated_client(other).post(path).status_code == 404
    assert authenticated_client(member).post(f"/api/v1/member/makerspaces/{space.pk}/payments/{row.pk + 1}/checkout").status_code == 404
    provider.assert_not_called()

    Payment.objects.filter(pk=row.pk).update(stripe_checkout_url="")
    result = authenticated_client(member).post(path)
    assert result.status_code == 200, result.data
    assert result.data == {"checkout_url": new_link}
    row.refresh_from_db()
    assert row.stripe_checkout_url == row.checkout_url == new_link
    assert authenticated_client(member).post(path).data == result.data
    provider.assert_called_once()


def test_legacy_checkout_reuses_saved_url_but_cannot_create_a_second_rail():
    space = make_space("checkout-existing-rail")
    member = make_member("checkout-existing-rail-member", space)
    row = payment(space, member, Payment.SubjectType.BOOKING, 1)
    link = "https://checkout.stripe.test/older-session"
    Payment.objects.filter(pk=row.pk).update(
        online_rail=Payment.OnlineRail.NATIVE_PAYMENT_INTENT,
        stripe_checkout_url=link,
    )
    client = authenticated_client(member)
    path = f"/api/v1/member/makerspaces/{space.pk}/payments/{row.pk}/checkout"
    assert client.post(path).data == {"checkout_url": link}

    Payment.objects.filter(pk=row.pk).update(stripe_checkout_url="")
    response = client.post(path)
    assert response.status_code == 409 and response.data["code"] == "payment_rail_conflict"


@pytest.mark.parametrize("platform", [False, True], ids=["tenant", "platform"])
def test_settings_api_validates_before_first_write_and_records_one_atomic_audit(
    platform, monkeypatch, settings,
):
    settings.PLATFORM_DOMAIN_SUFFIX = ".managed.test" if platform else ""
    space = make_space("payment-settings-boundary")
    if platform:
        actor = User.objects.create_superuser(username="payment-platform-operator")
        path = reverse("admin-platform-payment-settings")
        rows = PlatformStripeConnectSettings.objects.filter(pk=1)
        rows.delete()
        action, field, invalid, valid = "platform.stripe_connect_settings_updated", "application_fee_bps", 10001, 125
        previous = PlatformStripeConnectSettings().application_fee_bps
    else:
        actor = make_member("payment-tenant-operator", space)
        path = f"/api/v1/admin/makerspace/{space.pk}/payment-settings"
        rows = MakerspacePaymentSettings.objects.filter(makerspace=space)
        action, field, invalid, valid = "payments.settings_updated", "default_currency", "?", "eur"
        previous = MakerspacePaymentSettings().default_currency
    client = authenticated_client(actor)
    assert client.patch(path, {field: invalid}, format="json", HTTP_HOST="localhost").status_code == 400
    assert not rows.exists()

    with monkeypatch.context() as patch:
        patch.setattr("apps.payments.credential_validation.audit.record", Mock(side_effect=RuntimeError("audit failed")))
        with pytest.raises(RuntimeError, match="audit failed"):
            client.patch(path, {field: valid}, format="json", HTTP_HOST="localhost")
    assert not rows.exists()

    assert client.patch(path, {field: valid}, format="json", HTTP_HOST="localhost").status_code == 200
    saved = rows.get()
    entry = AuditLog.objects.get(action=action, target_id=str(saved.pk))
    assert (entry.actor_id, entry.makerspace_id) == (actor.pk, None if platform else space.pk)
    assert entry.meta["changed_fields"] == [field]
    assert entry.meta["before"][field] == previous
    assert entry.meta["after"][field] == valid

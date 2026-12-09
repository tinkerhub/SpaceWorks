from unittest.mock import patch

import pytest
from django.contrib import admin
from django.test import RequestFactory
from django.urls import resolve, reverse

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest
from apps.machines.models import MachineServiceRequest, MachineType, ServiceQueue
from apps.makerspaces.models import Makerspace, MakerspaceRole
from apps.makerspaces.origin_scope import staff_origin_scope_allows
from apps.makerspaces.origin_scope_routes import authoritative_route_resolution
from apps.payments.models import MakerspacePaymentSettings, PlatformStripeConnectSettings
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("route", ["hardware_requests:guest-admin-request-issue", "admin-machine-service-request-cancel"])
def test_request_action_is_bound_to_the_requested_tenant(route):
    own = make_space("guest-issue-origin")
    other = make_space("guest-issue-other")
    for space in (own, other):
        space.frontend_domain = f"{space.slug}.example.test"
        space.frontend_domain_status = Makerspace.DomainStatus.VERIFIED
        space.save(update_fields=["frontend_domain", "frontend_domain_status"])
    requester = make_member("guest-issue-member", own)
    if route == "hardware_requests:guest-admin-request-issue":
        target = HardwareRequest.objects.create(
            makerspace=own, requester=requester, requester_username=requester.username,
        )
    else:
        machine_type = MachineType.objects.create(makerspace=own, slug="laser", name="Laser")
        queue = ServiceQueue.objects.create(makerspace=own, machine_type=machine_type, name="Laser queue")
        target = MachineServiceRequest.objects.create(
            makerspace=own, requester=requester, queue=queue, title="Cut panels",
        )
    path = reverse(route, args=[target.pk])

    for origin, allowed in ((own, True), (other, False)):
        request = RequestFactory().post(path, HTTP_ORIGIN=f"https://{origin.frontend_domain}")
        request.resolver_match = resolve(path)
        assert authoritative_route_resolution(request) == ({own.pk}, True)
        assert staff_origin_scope_allows(request) is allowed


def test_direct_staff_attachment_rejects_member_and_stale_empty_grants(monkeypatch):
    from apps.accounts import rbac
    from apps.admin_api import views_memberships

    space = make_space("staff-role-admission")
    actor = make_member("staff-role-manager", space)
    client = authenticated_client(actor)
    path = reverse("admin-membership-list-create", args=[space.pk])
    member = MakerspaceRole.objects.get(makerspace=space, slug="member")
    staff = MakerspaceRole.objects.create(
        makerspace=space, name="Temporary", slug="temporary", granted_actions=[rbac.Action.VIEW_INVENTORY],
    )
    original_attach = views_memberships.attach_staff_membership

    def clear_grants(**kwargs):
        MakerspaceRole.objects.filter(pk=staff.pk).update(granted_actions=[])
        return original_attach(**kwargs)

    monkeypatch.setattr(views_memberships, "attach_staff_membership", clear_grants)
    for target in (member, staff):
        response = client.post(path, {"username": "would-be-member", "role_id": target.pk}, format="json")
        assert response.status_code == 400, response.data
        assert "role_id" in response.data
        assert not User.objects.filter(username="would-be-member").exists()


def test_native_access_actions_share_locked_audit_and_roll_back_on_failure():
    space = make_space("control-access-tenant")
    actor = User.objects.create_superuser(username="control-access-root")
    target = make_member("control-access-target", space)
    model_admin = admin.site._registry[User]
    request = RequestFactory().post("/control/accounts/user/", {
        "apply": "yes", "status": User.AccessStatus.SUSPENDED, "reason": "Private reason",
    })
    request.user = actor
    selected = User.objects.filter(pk=target.pk)
    with patch.object(model_admin, "message_user"):
        with (
            patch("apps.admin_api.services_user_access.audit.record", side_effect=RuntimeError),
            pytest.raises(RuntimeError),
        ):
            model_admin.restrict_access(request, selected)
        target.refresh_from_db()
        assert target.access_status == User.AccessStatus.ACTIVE
        model_admin.restrict_access(request, selected)
        model_admin.restore_access(request, selected)
        model_admin.restore_access(request, selected)

    events = list(AuditLog.objects.filter(
        action__in=("user.access_restricted", "user.access_restored"),
        actor=actor, makerspace=space, target_type="accounts.user", target_id=str(target.pk),
    ).order_by("pk").values_list("action", "meta"))
    assert [action for action, _meta in events] == ["user.access_restricted", "user.access_restored"]
    assert events[0][1]["before"] == {"status": User.AccessStatus.ACTIVE}
    assert events[1][1]["before"] == {"status": User.AccessStatus.SUSPENDED}
    assert "Private reason" not in str(events)


@pytest.mark.parametrize("platform", [False, True])
def test_payment_settings_patch_validates_before_creation_and_commits_with_audit(settings, platform):
    settings.PLATFORM_DOMAIN_SUFFIX = ".managed.test"
    space = make_space("settings-audit-atomic")
    if platform:
        model = PlatformStripeConnectSettings
        actor = User.objects.create_superuser(username="payment-settings-root")
        path = reverse("admin-platform-payment-settings")
        invalid, valid = {"application_fee_bps": 10001}, {"application_fee_bps": 42}
        action, event_space = "platform.stripe_connect_settings_updated", None
        key, previous, updated = "application_fee_bps", 0, 42
        rows = model.objects.filter(pk=1)
    else:
        model = MakerspacePaymentSettings
        actor = make_member("payment-settings-manager", space)
        path = reverse("admin-makerspace-payment-settings", args=[space.pk])
        invalid, valid = {"default_currency": "invalid"}, {"default_currency": "eur"}
        action, event_space = "payments.settings_updated", space
        key, previous, updated = "default_currency", model().default_currency, "eur"
        rows = model.objects.filter(makerspace=space)
    client = authenticated_client(actor)
    refused = client.patch(path, invalid, format="json", HTTP_HOST="localhost")
    assert refused.status_code == 400
    assert key in refused.data
    assert not rows.exists()

    with (
        patch("apps.payments.credential_validation.audit.record", side_effect=RuntimeError("audit failed")),
        pytest.raises(RuntimeError, match="audit failed"),
    ):
        client.patch(path, valid, format="json", HTTP_HOST="localhost")
    assert not rows.exists()

    response = client.patch(path, valid, format="json", HTTP_HOST="localhost")
    assert response.status_code == 200, response.data
    saved = rows.get()
    assert getattr(saved, key) == updated
    event = AuditLog.objects.get(action=action, target_id=str(saved.pk), target_type=model._meta.label_lower)
    assert event.actor_id == actor.pk and event.makerspace == event_space
    assert event.meta["changed_fields"] == [key]
    assert event.meta["before"][key] == previous
    assert event.meta["after"][key] == updated

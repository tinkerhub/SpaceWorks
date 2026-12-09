import socket
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse

from apps.accounts import rbac
from apps.accounts.models import User
from apps.admin_api import views_member_memberships, views_memberships
from apps.admin_api.services_user_access import change_user_access
from apps.apiclients.models import ApiKeyRequest
from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.makerspaces.models import (
    Makerspace,
    MakerspaceMembership,
    MakerspaceRole,
    MembershipRequest,
)
from tests.return_helpers import (
    authenticated_client,
    make_member,
    make_product,
    make_space,
)
from tests.test_notification_admin_api import destinations_url

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("query_param", ["makerspace", "makerspace_id"])
def test_staff_origin_filters_require_the_same_tenant_in_all_three_lists(query_param):
    space = make_space("origin-filter")
    space.frontend_domain = "staff-origin.example.test"
    space.frontend_domain_status = Makerspace.DomainStatus.VERIFIED
    space.save(update_fields=["frontend_domain", "frontend_domain_status"])
    other = make_space("origin-filter-other")
    actor = make_member("origin-filter-manager", space)
    MakerspaceMembership.objects.create(
        makerspace=other, user=actor, role=MakerspaceMembership.Role.SPACE_MANAGER,
    )
    expected = {}
    for tenant in (space, other):
        record(actor, "settings.test", makerspace=tenant, target=tenant)
        product = make_product(tenant, available_quantity=9, needs_fix_quantity=1)
        key_request = ApiKeyRequest.objects.create(
            makerspace=tenant, requester=actor, label=tenant.slug,
        )
        if tenant == space:
            expected = {
                "admin-audit-logs": ("target_id", str(space.pk)),
                "admin-needs-fix-shelf": ("id", product.pk),
                "admin-api-key-requests": ("id", key_request.pk),
            }
    client = authenticated_client(actor)
    for view, (key, value) in expected.items():
        response = client.get(
            reverse(view), {query_param: space.pk},
            HTTP_ORIGIN=f"https://{space.frontend_domain}",
        )
        assert response.status_code == 200, (view, response.data)
        rows = response.data["results"] if isinstance(response.data, dict) else response.data
        assert [row[key] for row in rows] == [value]


def _ceiling_case():
    space = make_space("staff-ceiling-audit")
    actor = make_member("limited-staff-manager", space)
    role = MakerspaceRole.objects.get(
        makerspace=space, legacy_role=MakerspaceMembership.Role.SPACE_MANAGER,
    )
    role.granted_actions = [rbac.Action.MANAGE_MAKERSPACE, rbac.Action.VIEW_INVENTORY]
    role.save(update_fields=["granted_actions"])
    actor.makerspace_memberships.filter(makerspace=space).update(assigned_role=role)
    return space, actor


def test_fixed_role_attachment_obeys_locked_grant_ceiling():
    space, actor = _ceiling_case()
    response = authenticated_client(actor).post(
        reverse("admin-users-inventory-managers"),
        {
            "username": "excess-grant-user", "makerspace_id": space.pk,
            "role": MakerspaceMembership.Role.INVENTORY_MANAGER,
        },
        format="json",
    )
    assert response.status_code == 403
    assert not User.objects.filter(username="excess-grant-user").exists()


def test_generic_attachment_revalidates_grants_on_the_row_it_will_assign(monkeypatch):
    space, actor = _ceiling_case()
    role = MakerspaceRole.objects.create(
        makerspace=space, name="Custom Staff", slug="custom-staff",
        granted_actions=[rbac.Action.VIEW_INVENTORY],
    )
    attach = views_memberships.attach_staff_membership

    def update_before_attachment(**kwargs):
        MakerspaceRole.objects.filter(pk=role.pk).update(granted_actions=[rbac.Action.MANAGE_MACHINES])
        return attach(**kwargs)

    monkeypatch.setattr(views_memberships, "attach_staff_membership", update_before_attachment)
    response = authenticated_client(actor).post(
        reverse("admin-membership-list-create", args=[space.pk]),
        {"username": "stale-role-target", "role_id": role.pk}, format="json",
    )
    assert response.status_code == 403
    assert not User.objects.filter(username="stale-role-target").exists()


def test_membership_approval_uses_locked_role_grants_instead_of_a_stale_lookup(monkeypatch):
    space, actor = _ceiling_case()
    role = MakerspaceRole.objects.create(
        makerspace=space, name="Approval Role", slug="approval-role",
        granted_actions=[rbac.Action.VIEW_INVENTORY],
    )
    candidate = User.objects.create_user(
        username="join-audit-candidate", email="join-audit-candidate@example.test",
    )
    application = MembershipRequest.objects.create(
        makerspace=space, user=candidate,
        kind=MembershipRequest.Kind.REQUEST, state=MembershipRequest.State.REQUESTED,
    )
    MakerspaceRole.objects.filter(pk=role.pk).update(granted_actions=[rbac.Action.MANAGE_MACHINES])
    monkeypatch.setattr(views_member_memberships, "_role", lambda *_args: role)
    response = authenticated_client(actor).post(
        reverse("admin-membership-request-approve", args=[application.pk]),
        {"role_id": role.pk}, format="json",
    )
    assert response.status_code == 403
    application.refresh_from_db()
    assert application.state == MembershipRequest.State.REQUESTED


def test_repeat_legacy_revoke_does_not_emit_an_extra_staff_event():
    space = make_space("legacy-revoke-audit")
    actor = make_member("legacy-revoke-audit-manager", space)
    user = make_member(
        "legacy-revoke-audit-member", space, membership_role=MakerspaceMembership.Role.INVENTORY_MANAGER,
        role=User.Role.REQUESTER,
    )
    membership = user.makerspace_memberships.get(makerspace=space)
    client = authenticated_client(actor)
    url = reverse("admin-membership-revoke", args=[membership.pk])
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 204
    event = AuditLog.objects.get(
        action="staff.membership_revoked", target_id=str(user.pk), makerspace=space,
    )
    assert event.meta["before"]["status"] == "active"
    assert event.meta["after"]["status"] == "revoked"


@pytest.mark.parametrize("operation", ["install", "uninstall"])
def test_module_mutation_rechecks_makerspace_visibility_before_writing(monkeypatch, operation):
    from apps.admin_api import views_modules

    actor = User.objects.create_superuser(username="module-visibility-audit")
    space = make_space("module-visibility-audit")
    visible_makerspace = views_modules._makerspace

    def hide_after_admission(makerspace_id, *, lock=False):
        admitted = visible_makerspace(makerspace_id, lock=lock)
        if not lock:
            Makerspace.objects.filter(pk=admitted.pk).update(superadmin_access_enabled=False)
        return admitted

    monkeypatch.setattr(views_modules, "_makerspace", hide_after_admission)
    response = authenticated_client(actor).post(
        reverse(f"admin-module-{operation}", args=[space.pk]), {"key": "events"}, format="json",
    )
    assert response.status_code == 404
    space.refresh_from_db()
    assert not space.superadmin_access_enabled


def test_access_update_rolls_back_on_audit_failure_and_tracks_status_without_reason():
    actor = User.objects.create_superuser(username="access-audit-root", password="temporary")
    target = User.objects.create_user(username="access-audit-target")
    reason = "Private account details in free text"
    with (
        patch("apps.admin_api.services_user_access.audit.record", side_effect=RuntimeError),
        pytest.raises(RuntimeError),
    ):
        change_user_access(actor, target.pk, User.AccessStatus.SUSPENDED, reason)
    target.refresh_from_db()
    assert target.access_status == User.AccessStatus.ACTIVE
    assert target.restriction_reason == ""

    change_user_access(actor, target.pk, User.AccessStatus.SUSPENDED, reason)
    change_user_access(actor, target.pk, User.AccessStatus.ACTIVE)
    change_user_access(actor, target.pk, User.AccessStatus.ACTIVE)
    restriction = AuditLog.objects.get(target_id=str(target.pk), action="user.access_restricted")
    restore = AuditLog.objects.get(target_id=str(target.pk), action="user.access_restored")
    assert restriction.actor_id == restore.actor_id == actor.pk
    assert restriction.meta["after"]["status"] == User.AccessStatus.SUSPENDED
    assert restore.meta["before"]["status"] == User.AccessStatus.SUSPENDED
    assert reason not in str(restriction.meta)


def test_integration_patch_preserves_unrelated_writes_and_audits_old_and_new(monkeypatch):
    space = make_space("integration-audit")
    actor = make_member("integration-audit-manager", space)
    from apps.admin_api.api_client_settings_views import ApiIntegrationSettingsView

    persist = ApiIntegrationSettingsView.perform_update

    def update_after_validation(view, serializer):
        Makerspace.objects.filter(pk=space.pk).update(storage_bytes_used=42)
        return persist(view, serializer)

    monkeypatch.setattr(ApiIntegrationSettingsView, "perform_update", update_after_validation)
    response = authenticated_client(actor).patch(
        reverse("admin-api-settings", args=[space.pk]), {"default_loan_days": 81}, format="json",
    )
    assert response.status_code == 200, response.data
    previous = space.default_loan_days
    space.refresh_from_db()
    assert space.storage_bytes_used == 42
    entry = AuditLog.objects.get(action="api_integration.updated", makerspace=space)
    assert entry.meta["before"] == {"default_loan_days": previous}
    assert entry.meta["after"] == {"default_loan_days": 81}


def test_destination_edit_keeps_a_newly_rotated_credential(monkeypatch, settings):
    from apps.admin_api.serializers_notification_destinations import (
        NotificationDestinationWriteSerializer,
    )
    from apps.integrations.models_destinations import NotificationDestination

    settings.API_CLIENT_ENC_KEY = Fernet.generate_key().decode()
    monkeypatch.setattr(
        "apps.integrations.webhook_validation.socket.getaddrinfo",
        lambda _host, port, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", port)),
        ],
    )
    space = make_space("destination-audit")
    actor = make_member("destination-audit-manager", space)
    client = authenticated_client(actor)
    create = client.post(
        destinations_url(space),
        {"channel": "slack", "label": "General", "webhook_url": "https://hooks.example/old"},
        format="json",
    )
    assert create.status_code == 201, create.data
    destination_id = create.data["id"]
    validate = NotificationDestinationWriteSerializer.validate
    rotated_url = "https://hooks.example/rotated"

    def rotate_during_validation(serializer, attrs):
        data = validate(serializer, attrs)
        row = NotificationDestination.objects.get(pk=destination_id)
        row.set_webhook_url(rotated_url)
        row.save(update_fields=["webhook_url"])
        return data

    monkeypatch.setattr(NotificationDestinationWriteSerializer, "validate", rotate_during_validation)
    response = client.put(
        f"{destinations_url(space)}/{destination_id}",
        {"channel": "slack", "label": "General", "is_active": False}, format="json",
    )
    assert response.status_code == 200, response.data
    assert NotificationDestination.objects.get(pk=destination_id).get_webhook_url() == rotated_url
    entry = AuditLog.objects.get(action="notification.destination_updated")
    assert entry.target_id == str(destination_id)
    assert entry.meta["before"]["is_active"] is True
    assert entry.meta["after"]["is_active"] is False
    assert rotated_url not in str(entry.meta)

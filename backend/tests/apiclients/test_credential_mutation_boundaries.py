from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.contrib.admin import AdminSite
from django.test import RequestFactory
from django.urls import reverse

from apps.accounts.models import User
from apps.admin_api.api_client_views import ApiClientDetailView
from apps.apiclients.admin import ApiClientAdmin
from apps.apiclients.models import ApiClient, ApiKeyRequest
from apps.apiclients.request_resolution import resolve_api_key_request
from apps.audit.models import AuditLog
from tests.return_helpers import authenticated_client, make_member, make_space

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def credential_encryption(settings):
    settings.API_CLIENT_ENC_KEY = Fernet.generate_key().decode()


def test_ordinary_api_client_patch_preserves_rotation_after_validation(monkeypatch):
    space = make_space("client-edit-after-rotation")
    actor = make_member("client-edit-manager", space)
    client = authenticated_client(actor)
    credential, _ = ApiClient.issue(
        makerspace=space, label="Old label", scopes=["public:read"],
        allowed_origins=["https://client.example.test"], client_type="server",
    )
    persist = ApiClientDetailView.perform_update
    rotated = {}

    def rotate_then_update(view, serializer):
        response = client.post(reverse("admin-api-client-rotate-secret", args=[credential.pk]))
        assert response.status_code == 200, response.data
        rotated["secret"] = response.data["client_secret"]
        return persist(view, serializer)

    monkeypatch.setattr(ApiClientDetailView, "perform_update", rotate_then_update)
    response = client.patch(
        reverse("admin-api-client", args=[credential.pk]), {"label": "New label"}, format="json",
    )
    assert response.status_code == 200, response.data
    credential.refresh_from_db()
    assert credential.get_secret() == rotated["secret"]
    assert credential.previous_secret_valid_until is not None
    entry = AuditLog.objects.get(action="api_client.updated", target_id=str(credential.pk))
    assert entry.meta["before"]["label"] == "Old label"
    assert entry.meta["after"]["label"] == "New label"
    assert rotated["secret"] not in str(entry.meta)


def test_rotation_retry_with_stale_etag_preserves_the_first_grace_period():
    space = make_space("rotation-if-match")
    actor = make_member("rotation-if-match-manager", space)
    client = authenticated_client(actor)
    credential, initial_secret = ApiClient.issue(
        makerspace=space, label="Conditional", scopes=["public:read"],
        allowed_origins=["https://client.example.test"],
    )
    tag = client.get(reverse("admin-api-client", args=[credential.pk]))["ETag"]
    path = reverse("admin-api-client-rotate-secret", args=[credential.pk])
    changed = client.post(path, HTTP_IF_MATCH=tag)
    assert changed.status_code == 200, changed.data
    assert client.post(path, HTTP_IF_MATCH=tag).status_code == 412
    credential.refresh_from_db()
    from apps.apiclients.crypto import decrypt_secret

    assert decrypt_secret(credential.previous_secret_encrypted) == initial_secret
    assert credential.get_secret() == changed.data["client_secret"]
    assert AuditLog.objects.filter(action="api_client.secret_rotated", target_id=str(credential.pk)).count() == 1


def test_native_edit_preserves_a_concurrent_secret_write_and_audits_client_delta():
    space = make_space("native-api-client-audit")
    actor = User.objects.create_superuser(username="native-api-client-root")
    client, _ = ApiClient.issue(
        makerspace=space, label="Original", scopes=["public:read"],
        allowed_origins=["https://client.example.test"],
    )
    stale = ApiClient.objects.get(pk=client.pk)
    stale.label = "Renamed"
    client.set_secret("replacement-only-for-this-test")
    client.save(update_fields=["secret_encrypted"])
    model_admin = ApiClientAdmin(ApiClient, AdminSite())
    request = RequestFactory().post("/control/apiclients/apiclient/")
    request.user = actor
    form = SimpleNamespace(
        changed_data=["label", "smtp_password"],
        cleaned_data={"label": "Renamed", "smtp_password": "smtp-password-for-testing"},
    )

    model_admin.save_model(request, stale, form, change=True)

    client.refresh_from_db()
    assert client.label == "Renamed"
    assert client.get_secret() == "replacement-only-for-this-test"
    entry = AuditLog.objects.get(action="control.object_updated", target_id=str(client.pk))
    assert entry.actor_id == actor.pk
    assert entry.meta["detail"]["before"]["label"] == "Original"
    assert entry.meta["detail"]["after"]["label"] == "Renamed"
    assert entry.meta["detail"]["settings_before"] == {"smtp_password_set": False}
    assert entry.meta["detail"]["settings_after"] == {"smtp_password_set": True}
    assert "smtp-password-for-testing" not in str(entry.meta)
    assert client.get_secret() not in str(entry.meta)
    model_admin.delete_model(request, client)
    assert not ApiClient.objects.filter(pk=client.pk).exists()
    assert AuditLog.objects.filter(action="control.object_deleted", target_id=str(client.pk)).exists()


@pytest.mark.parametrize("approve_first", [False, True])
def test_stale_api_key_approval_cannot_issue_or_replace_a_resolved_request(
    approve_first, django_capture_on_commit_callbacks, monkeypatch,
):
    space = make_space("key-request-single-resolution")
    actor = User.objects.create_superuser(username="key-request-root")
    request = ApiKeyRequest.objects.create(
        label="Client", makerspace=space, allowed_origins=["https://client.example.test"],
    )
    stale = ApiKeyRequest.objects.get(pk=request.pk)
    notifications = []
    monkeypatch.setattr(
        "apps.apiclients.request_resolution.notify_api_key_request_resolved",
        lambda resolved: notifications.append(resolved.status),
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert resolve_api_key_request(actor=actor, candidate=request, approve=approve_first)
        assert resolve_api_key_request(actor=actor, candidate=stale, approve=True) is None
        assert resolve_api_key_request(actor=actor, candidate=stale, approve=False) is None
    request.refresh_from_db()
    expected = ApiKeyRequest.Status.APPROVED if approve_first else ApiKeyRequest.Status.REJECTED
    assert request.status == expected
    assert ApiClient.objects.filter(makerspace=space).count() == int(approve_first)
    assert notifications == [expected]
    entry = AuditLog.objects.get(
        action=f"api_key_request.{expected}", target_id=str(request.pk),
    )
    assert entry.meta["before"] == ApiKeyRequest.Status.PENDING
    assert entry.meta["after"] == expected

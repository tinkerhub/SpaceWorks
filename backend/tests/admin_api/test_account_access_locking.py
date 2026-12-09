import pytest
from django.db import connection
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.admin_api import services_user_access
from apps.admin_api.services_staff import attach_staff_membership
from apps.admin_api.services_user_access import change_user_access
from apps.audit.models import AuditLog
from apps.makerspaces.models import MakerspaceMembership, MakerspaceRole
from tests.return_helpers import make_member, make_space

pytestmark = pytest.mark.django_db


def test_restore_access_locks_makerspace_before_user_and_checks_quota(settings):
    settings.PLATFORM_DOMAIN_SUFFIX = ".managed.example.test"
    space = make_space("restore-staff-quota")
    space.resource_limit_overrides = {"staff": 0}
    space.save(update_fields=["resource_limit_overrides"])
    actor = User.objects.create_superuser(username="restore-staff-root", password="temporary")
    target = make_member("restore-staff-target", space)
    target.access_status = User.AccessStatus.RESTRICTED
    target.save(update_fields=["access_status"])
    locked = []

    def capture(execute, sql, params, many, context):
        if "FOR UPDATE" in sql or "FOR NO KEY UPDATE" in sql:
            if 'FROM "makerspaces_makerspace"' in sql:
                locked.append("makerspace")
            elif 'FROM "accounts_user"' in sql:
                locked.append("user")
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture), pytest.raises(ValidationError) as error:
        change_user_access(actor, target.pk, User.AccessStatus.ACTIVE)

    assert locked == ["makerspace", "user"]
    assert error.value.get_codes()["limit"] == "limit_reached"
    target.refresh_from_db()
    assert target.access_status == User.AccessStatus.RESTRICTED

    space.resource_limit_overrides = {"staff": 1}
    space.save(update_fields=["resource_limit_overrides"])
    assert change_user_access(actor, target.pk, User.AccessStatus.ACTIVE).access_status == User.AccessStatus.ACTIVE


def test_staff_attachment_uses_current_standing_when_checking_quota(monkeypatch, settings):
    settings.PLATFORM_DOMAIN_SUFFIX = ".managed.example.test"
    space = make_space("attach-after-restore")
    space.resource_limit_overrides = {"staff": 0}
    space.save(update_fields=["resource_limit_overrides"])
    role = MakerspaceRole.objects.get(makerspace=space, legacy_role="inventory_manager")
    actor = User.objects.create_superuser(username="attach-after-restore-root", password="temporary")
    target = User.objects.create_user(username="attach-after-restore-user", access_status=User.AccessStatus.RESTRICTED)
    User.objects.filter(pk=target.pk).update(access_status=User.AccessStatus.ACTIVE)
    monkeypatch.setattr(User.objects, "get_or_create", lambda **kwargs: (target, False))

    with pytest.raises(ValidationError) as error:
        attach_staff_membership(actor=actor, makerspace=space, username=target.username, role=role)

    assert error.value.get_codes()["limit"] == "limit_reached"
    assert not MakerspaceMembership.objects.filter(makerspace=space, user=target).exists()


def test_password_reset_rechecks_hidden_memberships_before_writing(monkeypatch):
    actor = User.objects.create_superuser(username="reset-hidden-attachment-root", password="temporary")
    target = User.objects.create_user(username="reset-hidden-attachment-user", password="original-pass-73")
    hidden = make_space("reset-hidden-attachment-space")
    hidden.superadmin_access_enabled = False
    hidden.save(update_fields=["superadmin_access_enabled"])
    validate = services_user_access._validated_or_generated_password

    def attach_before_credential_write(password, user):
        MakerspaceMembership.objects.create(user=user, makerspace=hidden, role=MakerspaceMembership.Role.CUSTOM)
        return validate(password, user)

    monkeypatch.setattr(services_user_access, "_validated_or_generated_password", attach_before_credential_write)
    with pytest.raises(PermissionDenied, match="turned off superadmin access"):
        services_user_access.reset_user_password(actor, target.pk)

    target.refresh_from_db()
    assert target.check_password("original-pass-73")
    assert not target.must_change_password
    assert not AuditLog.objects.filter(target_id=str(target.pk), action__endswith="password_reset").exists()

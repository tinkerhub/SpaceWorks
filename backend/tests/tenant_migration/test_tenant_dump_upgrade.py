import pytest
from django.apps import apps
from django.core.management import CommandError
from django.db.migrations.state import ProjectState
from django.db.models.signals import pre_migrate

from apps.tenant_migration.models import TenantDumpCapture
from apps.tenant_migration.tenant_dump_capture import _claim_capture
from apps.tenant_migration.tenant_dump_catalog import CATALOG_SCHEMA_SHA256
from apps.tenant_migration.tenant_dump_derivation import _claim_derivation
from apps.tenant_migration.tenant_dump_errors import TenantDumpBuildError, TenantDumpVerificationError


# Catalog pinned on origin/main 1.0.0.
LEGACY_CATALOG = "eec345394bb1846b90dbaab14451ec22393730802b5b51cccd763a86139fb6ec"


def _migrate(*, registry=apps, plan=()):
    return pre_migrate.send(
        sender=apps.get_app_config("tenant_migration"),
        apps=registry,
        using="default",
        plan=plan,
    )


def test_fresh_install_has_no_capture_table_to_query():
    _migrate(registry=ProjectState().apps)


def test_reverse_only_plan_does_not_query_pending_captures():
    _migrate(plan=[(object(), True)])


@pytest.mark.django_db
def test_upgrade_requires_old_capture_drain_on_forward_and_empty_plans(django_user_model):
    user = django_user_model.objects.create_user(username="capture-upgrade")
    common = {
        "requested_by": user, "source_makerspace_id": 1, "source_makerspace_slug": "old-source",
        "superadmin_access_at_decision": False, "source_encryption_mode": False,
    }
    old = TenantDumpCapture.objects.create(
        **common, catalog_digest=LEGACY_CATALOG, status=TenantDumpCapture.Status.CAPTURED,
    )
    new = TenantDumpCapture.objects.create(**common, catalog_digest=CATALOG_SCHEMA_SHA256)
    terminal = TenantDumpCapture.objects.create(
        **common, catalog_digest=LEGACY_CATALOG, status=TenantDumpCapture.Status.PENDING_PUBLICATION,
    )
    for plan in ([(object(), False)], []):
        with pytest.raises(CommandError, match="Pause new tenant dump capture requests") as error:
            _migrate(plan=plan)
        assert str(old.pk) in str(error.value)
        assert str(new.pk) not in str(error.value)
        assert str(terminal.pk) not in str(error.value)

    # A capture that slips in after the pre-migration check can still be
    # derived on the outgoing image. The candidate leaves it untouched.
    with pytest.raises(TenantDumpVerificationError, match="release that started them"):
        _claim_derivation(old.pk)
    old.refresh_from_db()
    assert old.status == TenantDumpCapture.Status.CAPTURED

    requested = TenantDumpCapture.objects.create(**common, catalog_digest=LEGACY_CATALOG)
    with pytest.raises(TenantDumpBuildError, match="release that started them"):
        _claim_capture(requested.pk)
    requested.refresh_from_db()
    assert requested.status == TenantDumpCapture.Status.REQUESTED
    requested.status = TenantDumpCapture.Status.FAILED
    requested.save(update_fields=["status"])
    old.status = TenantDumpCapture.Status.PENDING_PUBLICATION
    old.save(update_fields=["status"])
    _migrate()

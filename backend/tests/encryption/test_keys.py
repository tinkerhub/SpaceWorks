import pytest
from cryptography.fernet import Fernet
from django.contrib import admin
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import override_settings
from unittest.mock import patch

from apps.audit.models import AuditLog
from apps.encryption.brokers.local import LocalMasterKeyBroker
from apps.encryption.cache import dek_cache
from apps.encryption.crypto import PiiKeyUnavailable
from apps.encryption.models import MakerspaceEncryptionKey
from apps.encryption.services import (
    disable_dek,
    get_or_create_active_dek,
    get_dek,
    rewrap_dek,
    rotate_dek,
)
from apps.makerspaces.models import Makerspace


@pytest.fixture
def makerspace(db):
    return Makerspace.objects.create(name="Encrypted Space", slug="encrypted-space")


@pytest.fixture
def encryption_settings():
    with override_settings(
        PII_ENCRYPTION_ENABLED=True,
        PII_KEY_BROKER="local",
        PII_MASTER_KEY=Fernet.generate_key().decode(),
        PII_MASTER_KEY_PREVIOUS="",
        PII_DEK_CACHE_TTL_SECONDS=300,
    ):
        dek_cache.clear()
        yield
        dek_cache.clear()


def test_first_use_creates_one_active_key_and_audits(makerspace, encryption_settings):
    first = get_or_create_active_dek(makerspace.id)
    again = get_or_create_active_dek(makerspace.id)
    assert first.key.id == again.key.id
    assert MakerspaceEncryptionKey.objects.filter(makerspace=makerspace, status="active").count() == 1
    assert AuditLog.objects.filter(action="encryption.dek_created", makerspace=makerspace).count() == 1


@pytest.mark.django_db(transaction=True)
def test_first_use_broker_runs_before_service_lock_and_adopts_concurrent_key(
    makerspace, encryption_settings, monkeypatch,
):
    create_dek = LocalMasterKeyBroker.create_dek
    winner = []

    def race_to_create(broker, makerspace_id, version):
        assert not connection.in_atomic_block
        monkeypatch.setattr(LocalMasterKeyBroker, "create_dek", create_dek)
        winner.append(get_or_create_active_dek(makerspace_id))
        return create_dek(broker, makerspace_id, version)

    monkeypatch.setattr(LocalMasterKeyBroker, "create_dek", race_to_create)
    actual = get_or_create_active_dek(makerspace.pk)

    assert actual.key.pk == winner[0].key.pk
    assert actual.dek == winner[0].dek
    assert AuditLog.objects.filter(action="encryption.dek_created", makerspace=makerspace).count() == 1


def test_rollback_key_cannot_poison_cache_when_the_version_is_reused(makerspace, encryption_settings):
    with pytest.raises(ValueError), transaction.atomic():
        rolled_back = get_or_create_active_dek(makerspace.pk)
        raise ValueError("roll back provisioning")
    created = get_or_create_active_dek(makerspace.pk)

    assert created.key.version == rolled_back.key.version
    assert get_dek(makerspace.pk, created.key.version) == created.dek != rolled_back.dek


def test_disabled_mode_does_not_need_or_create_key_rows(makerspace):
    with override_settings(PII_ENCRYPTION_ENABLED=False, PII_MASTER_KEY=""):
        assert Makerspace.objects.get(pk=makerspace.pk).name == "Encrypted Space"
        with pytest.raises(Exception):
            get_or_create_active_dek(makerspace.id)
    assert not MakerspaceEncryptionKey.objects.filter(makerspace=makerspace).exists()


def test_rotation_preserves_old_version_and_disable_fails_closed(makerspace, encryption_settings):
    from apps.accounts.models import User

    actor = User.objects.create_superuser(username="key-maintainer")
    first = get_or_create_active_dek(makerspace.id)
    second = rotate_dek(makerspace.id, actor=actor)
    assert second.key.version == 2
    assert get_dek(makerspace.id, first.key.version) == first.dek
    disable_dek(makerspace.id, first.key.version, actor=actor)
    with pytest.raises(PiiKeyUnavailable):
        get_dek(makerspace.id, first.key.version)
    rotation = AuditLog.objects.get(action="encryption.dek_rotated")
    disabled = AuditLog.objects.get(action="encryption.dek_disabled")
    assert rotation.actor_id == disabled.actor_id == actor.pk
    assert rotation.target_id == str(second.key.pk)
    assert rotation.meta["before"]["version"] == 1
    assert rotation.meta["after"]["version"] == 2
    assert disabled.meta["before"]["status"] == "rotated"
    assert disabled.meta["after"]["status"] == "disabled"


def test_cache_ttl_zero_and_rewrap_invalidate_entries(makerspace, encryption_settings):
    active = get_or_create_active_dek(makerspace.id)
    dek_cache.clear()
    with patch("apps.encryption.services.broker_for_backend", wraps=__import__(
        "apps.encryption.services", fromlist=["broker_for_backend"]
    ).broker_for_backend) as broker_for_backend:
        assert get_dek(makerspace.id, active.key.version) == active.dek
        assert get_dek(makerspace.id, active.key.version) == active.dek
        assert broker_for_backend.call_count == 1
    with override_settings(PII_DEK_CACHE_TTL_SECONDS=0):
        dek_cache.clear()
        with patch("apps.encryption.services.broker_for_backend", wraps=__import__(
            "apps.encryption.services", fromlist=["broker_for_backend"]
        ).broker_for_backend) as broker_for_backend:
            get_dek(makerspace.id, active.key.version)
            get_dek(makerspace.id, active.key.version)
            assert broker_for_backend.call_count == 2

    new_master = Fernet.generate_key().decode()
    old_master = __import__("django.conf", fromlist=["settings"]).settings.PII_MASTER_KEY
    with override_settings(PII_MASTER_KEY=new_master, PII_MASTER_KEY_PREVIOUS=old_master):
        rewrap_dek(makerspace.id, active.key.version)
        assert get_dek(makerspace.id, active.key.version) == active.dek
    assert AuditLog.objects.filter(action="encryption.dek_rewrapped").exists()


def test_constraints_and_every_delete_path_are_blocked(makerspace, encryption_settings):
    key = get_or_create_active_dek(makerspace.id).key
    with pytest.raises(IntegrityError), transaction.atomic():
        MakerspaceEncryptionKey.objects.create(
            makerspace=makerspace, version=1, wrapped_dek=b"x", broker_backend="local", broker_key_id="x"
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        MakerspaceEncryptionKey.objects.create(
            makerspace=makerspace, version=2, wrapped_dek=b"x", broker_backend="local", broker_key_id="x"
        )
    with pytest.raises(RuntimeError):
        key.delete()
    with pytest.raises(RuntimeError):
        MakerspaceEncryptionKey.objects.filter(pk=key.pk).delete()
    assert MakerspaceEncryptionKey not in admin.site._registry
    with pytest.raises(ProtectedError):
        makerspace.delete()
    with connection.cursor() as cursor, pytest.raises(Exception):
        cursor.execute("DELETE FROM encryption_makerspaceencryptionkey WHERE id = %s", [key.id])

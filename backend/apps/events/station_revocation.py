"""Revoke signed station sessions using the persisted credential version."""

from cryptography.fernet import InvalidToken
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from apps.apiclients.crypto import decrypt_secret
from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.events.models import EventCheckInStationCredential
from apps.tenant_migration.gate_runtime import assert_write_allowed


ACTION = "event.station_session_revoked"


def session_revoked(event, session_id, station_version):
    return AuditLog.objects.filter(
        makerspace_id=event.makerspace_id, action=ACTION,
        target_type=event._meta.label_lower, target_id=str(event.pk),
        meta__session_id=str(session_id), meta__station_version=station_version,
    ).exists()


@transaction.atomic
def revoke_session(event, session_id, station_version):
    from apps.events.services import _locked_event
    from apps.events.services_station import StationSecretUnavailable, _pin_material

    assert_write_allowed(event.makerspace_id)
    locked = _locked_event(event.pk)
    credential = EventCheckInStationCredential.objects.select_for_update().filter(
        event=locked, is_enabled=True, version=station_version,
    ).first()
    if credential is None:
        return
    credential.version += 1
    fields = ["version", "updated_at"]
    try:
        pin = decrypt_secret(credential.pin_ciphertext)
        credential.pin_digest = make_password(_pin_material(locked.pk, credential.version, pin))
        fields.append("pin_digest")
    except (InvalidToken, ImproperlyConfigured, StationSecretUnavailable, TypeError, ValueError):
        # Revocation must still succeed if the existing PIN can no longer be read.
        # Staff can rotate the disabled credential when the keys are available.
        credential.is_enabled = False
        credential.disabled_at = timezone.now()
        fields += ["is_enabled", "disabled_at"]
    credential.save(update_fields=fields)
    record(
        None, ACTION, makerspace=locked.makerspace, target=locked,
        meta={
            "session_id": str(session_id), "station_version": station_version,
            "before": {"revoked": False}, "after": {"revoked": True},
            "new_station_version": credential.version, "station_enabled": credential.is_enabled,
        },
    )

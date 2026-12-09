from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.hashers import check_password
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.events.checkin_tokens import read_station_cookie, sign_station_cookie
from apps.events.models import EventCheckInStationCredential
from apps.events.services_station import _pin_material, disable
from tests.events.checkin_helpers import make_event, make_space, make_staff
from tests.events.test_event_checkin_station import (
    STATION_HEADERS,
    enable_offline,
    rotate_station,
    start_station,
    station_settings,  # noqa: F401
    station_url,
)
from tests.tenant_migration.source_gate_helpers import close_gate


pytestmark = pytest.mark.django_db


def test_station_logout_revokes_a_previously_copied_cookie():
    space = make_space()
    enable_offline(space)
    event = make_event(space)
    station_data = rotate_station(event, make_staff(space))
    station, start = start_station(station_data)
    cookie = start.cookies["sw_event_station"].value

    logout = station.delete(
        station_url("event-check-in-station-session", station_data["public_token"]), **STATION_HEADERS,
    )
    assert logout.status_code == 204
    credential = EventCheckInStationCredential.objects.get(event=event)
    old_version = read_station_cookie(cookie)["version"]
    # The 1.0.0 resolver accepts a signed, unexpired cookie only when this row matches.
    assert not EventCheckInStationCredential.objects.filter(
        public_token=station_data["public_token"], is_enabled=True, version=old_version,
    ).exists()
    assert credential.version == old_version + 1
    assert check_password(_pin_material(event.pk, credential.version, station_data["pin"]), credential.pin_digest)
    station.cookies["sw_event_station"] = cookie
    response = station.get(
        station_url("event-check-in-station-roster", station_data["public_token"]), **STATION_HEADERS,
    )
    assert response.status_code == 403
    # A client may retry after the response was lost. It still cannot use the copied cookie.
    repeated = station.delete(
        station_url("event-check-in-station-session", station_data["public_token"]), **STATION_HEADERS,
    )
    assert repeated.status_code == 204
    audit = AuditLog.objects.get(action="event.station_session_revoked", target_id=str(event.pk))
    assert audit.meta["before"] == {"revoked": False}
    assert audit.meta["after"] == {"revoked": True}
    _, unlocked = start_station(station_data)
    assert unlocked.status_code == 204
    assert read_station_cookie(unlocked.cookies["sw_event_station"].value)["version"] == credential.version


def test_expired_station_logout_clears_cookie_without_revoking_the_current_version():
    space = make_space()
    enable_offline(space)
    event = make_event(space)
    station_data = rotate_station(event, make_staff(space))
    station, _ = start_station(station_data)
    token, version = station_data["public_token"], station_data["version"]
    station.cookies["sw_event_station"] = sign_station_cookie(
        public_token=token, version=version, session_id=uuid4(),
        expires_at=timezone.now() - timedelta(seconds=1),
    )

    response = station.delete(station_url("event-check-in-station-session", token), **STATION_HEADERS)
    assert response.status_code == 204
    assert str(response.cookies["sw_event_station"]["max-age"]) == "0"
    assert EventCheckInStationCredential.objects.get(event=event).version == version
    assert not AuditLog.objects.filter(action="event.station_session_revoked", target_id=str(event.pk)).exists()


def test_station_logout_cannot_revoke_the_credential_during_source_quiescence():
    space = make_space()
    enable_offline(space)
    event = make_event(space)
    staff = make_staff(space)
    station_data = rotate_station(event, staff)
    station, start = start_station(station_data)
    assert start.status_code == 204
    close_gate(space, staff)

    logout = station.delete(
        station_url("event-check-in-station-session", station_data["public_token"]),
        **STATION_HEADERS,
    )

    assert logout.status_code == 423
    assert logout.json()["code"] == "tenant_migration_quiesced"
    credential = EventCheckInStationCredential.objects.get(event=event)
    assert credential.version == station_data["version"]
    assert not AuditLog.objects.filter(
        action="event.station_session_revoked", target_id=str(event.pk)
    ).exists()


def test_repeat_station_disable_preserves_first_disable_time_and_record():
    space = make_space()
    enable_offline(space)
    event = make_event(space)
    staff = make_staff(space)
    rotate_station(event, staff)
    first = disable(event, actor=staff)
    second = disable(event, actor=staff)
    assert first.disabled_at == second.disabled_at
    assert AuditLog.objects.filter(action="event.station_disabled", target_id=str(event.pk)).count() == 1

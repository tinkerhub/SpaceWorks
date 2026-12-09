from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied

from apps.events.checkin_policy import download_is_open
from apps.events.checkin_roster import minimum_roster
from apps.events.checkin_tokens import build_lease
from apps.events.models import Event, EventCheckInStationCredential
from apps.events.organizer_authority import can_manage_event
from apps.events.station_revocation import session_revoked
from apps.tenant_migration.gate_runtime import assert_write_allowed
from apps.makerspaces.guards import require_feature_locked


class RosterWindowClosed(APIException):
    status_code = 409
    default_detail = "The offline roster is unavailable outside the event check-in window."
    default_code = "outside_window"


@transaction.atomic
def issue_roster(
    event,
    *,
    actor,
    kind,
    session_id=None,
    station_version=None,
):
    from apps.events import services

    assert_write_allowed(event.makerspace_id)
    locked = services._locked_event(event.pk)
    if kind == "staff" and not can_manage_event(actor, locked):
        raise PermissionDenied("Event authority changed.")
    locked.makerspace = require_feature_locked(
        locked.makerspace_id, "events.offline_checkin"
    )
    if locked.status not in (Event.Status.PUBLISHED, Event.Status.COMPLETED):
        raise RosterWindowClosed()
    if not download_is_open(locked):
        raise RosterWindowClosed()
    if kind == "station":
        credential = EventCheckInStationCredential.objects.select_for_update().filter(
            event=locked,
            is_enabled=True,
            version=station_version,
        ).first()
        if credential is None or session_revoked(locked, session_id, station_version):
            raise RosterWindowClosed()

    lease, lease_token = build_lease(
        locked,
        kind=kind,
        actor_id=actor.pk if actor is not None else None,
        session_id=session_id,
        station_version=station_version,
    )
    rows = minimum_roster(locked)
    services._audit(
        locked,
        actor,
        "event.checkin_roster_downloaded",
        locked,
        {
            "lease_id": lease["lease_id"],
            "station_version": station_version,
            "registration_count": len(rows),
            "expires_at": lease["expires_at"],
        },
    )
    return {
        "lease_token": lease_token,
        "lease_id": lease["lease_id"],
        "server_time": timezone.now(),
        "issued_at": lease["issued_at"],
        "expires_at": lease["expires_at"],
        "scan_opens_at": lease["scan_opens_at"],
        "scan_closes_at": lease["scan_closes_at"],
        "sync_deadline": lease["sync_deadline"],
        "event": {
            "id": locked.pk,
            "title": locked.title,
            "starts_at": locked.starts_at,
            "ends_at": locked.ends_at,
        },
        "registrations": rows,
    }

"""Check-in admission and replay for public machine-service intake."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.accounts.models import User
from apps.checkin import identity, verification
from apps.checkin.errors import denied
from apps.checkin.matching import normalize
from apps.checkin.throttles import CheckinMidThrottle, charge_verified_mid
from apps.encryption.write_fence import assert_mapped_write_allowed
from apps.hardware_requests.checkin_submit import require_mid
from apps.machines.models import MachineServiceRequest
from apps.machines.public_service_catalog import require_public_service
from apps.machines.service_idempotency import ServiceRetry
from apps.machines.service_request_policy import (
    request_machine_type,
    require_type_service,
)
from apps.makerspaces.models import Makerspace
from apps.makerspaces.request_access import checkin_requests_allowed
from apps.presence.guard import has_account_standing


def lock_public_service_admission(makerspace, actor, authorize):
    # PII maintenance takes the fence before row locks.
    assert_mapped_write_allowed(makerspace.pk)
    # Hardware submission and verified identity refresh lock the makerspace
    # before the user. NO KEY UPDATE keeps their audit FK checks compatible.
    space = get_object_or_404(Makerspace.objects.select_for_update(no_key=True), pk=makerspace.pk)
    if authorize is not None:
        try:
            actor.refresh_from_db(
                fields=["is_active", "access_status", "is_walk_in", "display_name", "email", "phone"],
                from_queryset=User.objects.select_for_update(no_key=True),
            )
        except User.DoesNotExist as exc:
            raise NotFound() from exc
        authorize(space, actor)
    return space


class CheckinServiceAdmission:
    def __init__(self, makerspace, user, data):
        self.makerspace = makerspace
        self.binding = verification.roster_binding(makerspace)
        self.mid = require_mid(data)
        self.name = data["name"]
        self.signed_in_user_id = user.pk if user.is_authenticated else None

    def retry(self, data):
        return ServiceRetry.from_checkin(
            self.makerspace.pk,
            {**data, "checkin_mid": self.mid, "name": normalize(self.name), "roster_binding": self.binding},
            authorize_replay=self._authorize_replay,
        )

    def _require_policy(self, space):
        require_public_service(space)
        if (
            not checkin_requests_allowed(space)
            or self.binding != verification.roster_binding(space)
        ):
            raise denied("not_checked_in", "Check-in settings changed. Reload the page and try again.")

    def _require_actor(self, user):
        if not has_account_standing(user):
            raise denied(
                "checkin_access_restricted",
                "Your makerspace access is restricted. Contact makerspace staff.",
            )
        identity.require_principal_account(user, self.signed_in_user_id)

    @transaction.atomic
    def _authorize_replay(self, row, locked_actor):
        space = get_object_or_404(
            Makerspace.objects.select_for_update(no_key=True), pk=self.makerspace.pk,
        )
        actor = locked_actor
        if actor is None:
            actor = get_object_or_404(User.objects.select_for_update(no_key=True), pk=row.member_id)
        self._require_policy(space)
        current = get_object_or_404(
            MachineServiceRequest.objects.select_related(
                "assigned_machine__machine_type", "bucket__machine__machine_type", "queue__machine_type",
            ),
            pk=row.pk, makerspace=space, member_id=actor.pk,
        )
        require_type_service(space, request_machine_type(current))
        self._require_actor(actor)
        return current

    def verify(self, request, view, *, throttles=(CheckinMidThrottle,)):
        # One upstream read, outside the write transaction. The preflight and
        # the locked write both apply current policy to the same matched entry.
        verification_started_at = timezone.now()
        entry = verification.verify(self.makerspace, mid=self.mid, typed_name=self.name)
        charge_verified_mid(request, view, self.makerspace, self.mid, throttles)

        def require_entry(space):
            self._require_policy(space)
            verification.require_eligible_entry(space, entry)

        # Principal resolution rechecks the roster under its own makerspace
        # lock before creating or refreshing the user for staged-file preparation.
        space = get_object_or_404(Makerspace, pk=self.makerspace.pk)
        require_entry(space)
        actor = identity.resolve_principal(
            space, entry, signed_in_user_id=self.signed_in_user_id,
            verified_binding=self.binding, verification_started_at=verification_started_at,
            require_roster_proof=True,
        ).user

        def authorize(space, actor):
            require_entry(space)
            verification.require_current_roster_revision(space, verification_started_at)
            self._require_actor(actor)

        return actor, authorize

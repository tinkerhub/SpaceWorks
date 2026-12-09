from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.audit import services as audit
from apps.accounts.claim_sessions import (
    claim_context,
    token_payload_for_context,
    validated_claim_session,
)
from apps.backup.not_restored import TenantNotRestored
from apps.makerspaces.guards import require_member_self_service
from apps.makerspaces.models import Makerspace, MakerspaceMembership
from apps.makerspaces.servability import is_servable
from apps.presence.geofence import evaluate_geofence, geofence_metadata
from apps.presence.guard import MemberPresenceRequired, has_account_standing
from apps.presence.models import MAX_DURATION_MINUTES, MIN_DURATION_MINUTES, PresenceSession
from apps.tenant_migration.gate_errors import (
    SourceMigrationGateClosed,
    SourceMigrationGateUnavailable,
)
from apps.tenant_migration.gate_runtime import boundary_tenant_write


def _active_sessions(user, makerspace, now, *, claim_id=None):
    rows = PresenceSession.objects.select_for_update().filter(
        member=user,
        makerspace=makerspace,
        ended_at__isnull=True,
        expires_at__gt=now,
    )
    if claim_id is not None:
        rows = rows.filter(created_via_claim_session_id=claim_id)
    return rows.order_by("-started_at", "-id")


def start_session(user, makerspace, duration_minutes, *, latitude=None, longitude=None, accuracy=None):
    if not MIN_DURATION_MINUTES <= duration_minutes <= MAX_DURATION_MINUTES:
        raise ValidationError({"duration_minutes": "Choose a session length between 15 and 480 minutes."})
    context = claim_context(user)
    with transaction.atomic():
        # Member checkout takes the makerspace before the account and membership.
        makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
        current_user = User.objects.select_for_update(no_key=True).filter(pk=user.pk).first()
        if not is_servable(makerspace) or not has_account_standing(current_user, allow_restricted=True):
            raise MemberPresenceRequired()
        require_presence_surface(current_user, makerspace)
        # ADVISORY by design (owner decision): browser-supplied coordinates are spoofable, so the geofence
        # is recorded for staff visibility but NEVER blocks a session. Do not convert this into a hard gate.
        geofence_result = evaluate_geofence(makerspace, latitude=latitude, longitude=longitude, accuracy=accuracy)
        membership = MakerspaceMembership.objects.select_for_update().filter(
            makerspace=makerspace, user=user, status="active"
        ).first()
        if membership is None:
            raise MemberPresenceRequired()
        claim = None
        if context is not None:
            claim = validated_claim_session(
                token_payload_for_context(context, user.pk), for_update=True
            )
            _validate_claim_scope(claim, user, makerspace)
        now = timezone.now()
        requested_duration = timedelta(minutes=duration_minutes)
        requested_expiry = now + requested_duration
        if claim is not None:
            requested_expiry = min(requested_expiry, claim.absolute_expires_at)
            if requested_expiry <= now:
                raise MemberPresenceRequired()
        active = list(
            _active_sessions(
                user,
                makerspace,
                now,
                claim_id=claim.pk if claim is not None else None,
            )
        )
        # Ordinary reuse is keyed on the session's DURATION, which is the shipped rule:
        # asking for the same length a moment later must return the same session, and
        # comparing against `now + duration` makes that impossible because the requested
        # expiry always moves forward. A claim-created start additionally requires the
        # existing session to sit inside the claim deadline, so the authorization a claim
        # produces can never outlive the claim itself.
        if active:
            expected_expiry = active[0].started_at + requested_duration
            if claim is not None:
                expected_expiry = min(expected_expiry, claim.absolute_expires_at)
            if active[0].expires_at == expected_expiry:
                return active[0]
        for session in active:
            session.ended_at = now
            session.ended_by = user
            session.end_reason = PresenceSession.EndReason.SUPERSEDED
            session.save(update_fields=["ended_at", "ended_by", "end_reason"])
            audit.record(
                user, "presence.superseded", makerspace=makerspace, target=session,
                meta={"before": {"ended_at": None}, "after": {
                    "ended_at": now.isoformat(), "end_reason": session.end_reason,
                }},
            )
        session = PresenceSession.objects.create(
            member=user,
            makerspace=makerspace,
            membership=membership,
            started_at=now,
            expires_at=requested_expiry,
            created_via_claim_session=claim,
        )
        audit.record(
            user, "presence.started", makerspace=makerspace, target=session,
            meta={**geofence_metadata(geofence_result), "before": None, "after": {
                "started_at": now.isoformat(), "expires_at": requested_expiry.isoformat(),
            }},
        )
        return session


def current_session(user, makerspace):
    rows = PresenceSession.objects.filter(
        member=user, makerspace=makerspace, ended_at__isnull=True,
        expires_at__gt=timezone.now(),
    )
    context = claim_context(user)
    if context is not None:
        rows = rows.filter(created_via_claim_session__session_id=context.session_id)
    return rows.order_by("-started_at", "-id").first()


def end_session(user, makerspace):
    context = claim_context(user)
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace.pk)
        User.objects.select_for_update(no_key=True).get(pk=user.pk)
        claim_id = None
        if context is not None:
            claim = validated_claim_session(
                token_payload_for_context(context, user.pk), for_update=True
            )
            _validate_claim_scope(claim, user, makerspace)
            claim_id = claim.pk
        now = timezone.now()
        sessions = list(_active_sessions(user, makerspace, now, claim_id=claim_id))
        for session in sessions:
            session.ended_at = now
            session.ended_by = user
            session.end_reason = PresenceSession.EndReason.USER_ENDED
            session.save(update_fields=["ended_at", "ended_by", "end_reason"])
            audit.record(
                user, "presence.ended", makerspace=makerspace, target=session,
                meta={"before": {"ended_at": None}, "after": {
                    "ended_at": now.isoformat(), "end_reason": session.end_reason,
                }},
            )
        return sessions[0] if sessions else None


def can_return_tools(user, makerspace):
    from apps.hardware_requests.self_checkout_admission import has_outstanding_public_loan
    from apps.presence.guard import WaiverAcceptanceRequired, require_active_member

    try:
        require_active_member(user, makerspace, allow_restricted=True)
    except (MemberPresenceRequired, WaiverAcceptanceRequired):
        return False
    return has_outstanding_public_loan(makerspace, user)


def require_presence_surface(user, makerspace):
    # A member may need a new session to settle a loan after lending was disabled.
    try:
        require_member_self_service(makerspace)
    except ValidationError:
        from apps.hardware_requests.self_checkout_admission import has_outstanding_public_loan

        if not has_outstanding_public_loan(makerspace, user):
            raise


def end_sessions_for_membership(actor, membership, reason="membership_revoked"):
    now = timezone.now()
    for session in _active_sessions(membership.user, membership.makerspace, now):
        session.ended_at = now
        session.ended_by = actor
        session.end_reason = reason
        session.save(update_fields=["ended_at", "ended_by", "end_reason"])
        audit.record(actor, "presence.ended_membership_revoked", makerspace=membership.makerspace, target=session)


def end_sessions_for_claim(claim, *, ended_at, actor, expected_makerspace_id=None):
    """Lock claim then end exactly the active presence rows carrying its FK.

    Callers own source admission before their row locks. Only defensive rejection
    cleanup supplies an expected tenant and harmlessly defers on stale provenance;
    canonical revocation keeps its strict inconsistency errors.
    """
    with transaction.atomic():
        from apps.accounts.models_claim import MemberClaimCode

        try:
            locked = (
                MemberClaimCode.objects.select_for_update(of=("self",))
                .select_related("membership")
                .get(pk=claim.pk)
            )
        except MemberClaimCode.DoesNotExist:
            if expected_makerspace_id is not None:
                return
            raise
        if (
            locked.session_id != claim.session_id
            or locked.membership_id != claim.membership_id
        ):
            if expected_makerspace_id is not None:
                return
            raise RuntimeError("Claim-session provenance is inconsistent.")
        if expected_makerspace_id is not None and (
            locked.membership.makerspace_id != expected_makerspace_id
            or locked.membership.user_id != claim.membership.user_id
            or not (
                locked.revoked_at is not None
                or (locked.absolute_expires_at and locked.absolute_expires_at <= ended_at)
            )
        ):
            return
        sessions = list(
            PresenceSession.objects.select_for_update().filter(
                created_via_claim_session=locked,
                member_id=locked.membership.user_id,
                makerspace_id=locked.membership.makerspace_id,
                ended_at__isnull=True,
                expires_at__gt=ended_at,
            )
        )
        if expected_makerspace_id is not None and any(
            session.membership_id != locked.membership_id for session in sessions
        ):
            return
        for session in sessions:
            session.ended_at = ended_at
            session.ended_by = actor
            session.end_reason = PresenceSession.EndReason.CLAIM_REVOKED
            session.save(update_fields=["ended_at", "ended_by", "end_reason"])
            audit.record(
                actor,
                "presence.ended_claim_revoked",
                makerspace=session.makerspace,
                target=session,
                meta={"claim_session_id": str(locked.session_id)},
            )


def expire_claim_presence(session_id):
    """Repair stale legacy presence after rejection; normal revoke is already atomic.

    Normal expiry is bounded by the claim deadline. This defensive cleanup must not
    mutate a frozen source or replace authentication's generic invalid-token response.
    """
    from apps.accounts.models_claim import MemberClaimCode

    claim = (
        MemberClaimCode.objects.select_related("membership")
        .filter(session_id=session_id).first()
    )
    now = timezone.now()
    if claim and (
        claim.revoked_at is not None
        or (claim.absolute_expires_at and claim.absolute_expires_at <= now)
    ):
        try:
            with boundary_tenant_write(claim.membership.makerspace_id):
                end_sessions_for_claim(
                    claim, ended_at=now, actor=None,
                    expected_makerspace_id=claim.membership.makerspace_id,
                )
        except (SourceMigrationGateClosed, SourceMigrationGateUnavailable, TenantNotRestored):
            return


def _validate_claim_scope(claim, user, makerspace):
    if (
        claim.membership.user_id != user.pk
        or claim.membership.makerspace_id != makerspace.pk
    ):
        raise PermissionDenied("Claim session does not belong to this member and makerspace.")

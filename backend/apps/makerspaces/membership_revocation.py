"""Audited membership and request revocation under the makerspace lock."""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.accounts import rbac
from apps.accounts.models import User
from apps.audit import services as audit
from apps.makerspaces.role_services import require_membership_manager
from apps.makerspaces.membership_activation import is_community_request, require_membership_module
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MembershipRequest


def revoke_membership(actor, membership, reason=""):
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=membership.makerspace_id)
        require_membership_manager(actor, makerspace)
        membership = MakerspaceMembership.objects.select_for_update().get(pk=membership.pk, makerspace=makerspace)
        actor_is_superadmin = actor.is_superuser or actor.role == User.Role.SUPERADMIN
        if not actor_is_superadmin and rbac.Action.MANAGE_MAKERSPACE in rbac.actions_for_membership(membership):
            raise PermissionDenied("Only a superadmin can revoke a makerspace manager.")
        before = {
            "status": membership.status,
            "can_refer": membership.can_refer,
            "can_verify": membership.can_verify,
        }
        changed = membership.status != "revoked"
        if changed:
            membership.status = "revoked"
            membership.revoked_at = timezone.now()
            membership.revoked_by = actor
            membership.revocation_reason = reason or ""
        membership.can_refer = False
        membership.can_verify = False
        if changed or before["can_refer"] or before["can_verify"]:
            membership.save()
            audit.record(
                actor, "membership.revoked", makerspace=makerspace, target=membership,
                meta={
                    "before": before,
                    "after": {"status": membership.status, "can_refer": False, "can_verify": False},
                },
            )
        if changed:
            from apps.makerspaces.membership_payments import cancel_for_membership

            cancel_for_membership(membership, actor)
        from apps.presence.services import end_sessions_for_membership
        end_sessions_for_membership(actor, membership)
        email = (membership.user.email or "").strip().lower()
        identity = Q(user_id=membership.user_id)
        if email:
            identity |= Q(user__isnull=True, invite_email__iexact=email)
        open_requests = MembershipRequest.objects.select_for_update().filter(
            identity, makerspace=makerspace,
            state__in=(MembershipRequest.State.REQUESTED, MembershipRequest.State.INVITED),
        )
        for request in open_requests.order_by("pk"):
            _revoke_request_row(actor, makerspace, request)
        return membership


def revoke_request(actor, request, reason=""):
    request = MembershipRequest.objects.select_related("makerspace").get(pk=request.pk)
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=request.makerspace_id)
        require_membership_manager(actor, makerspace)
        request = MembershipRequest.objects.select_for_update().get(pk=request.pk, makerspace=makerspace)
        if is_community_request(request, request.assigned_role):
            require_membership_module(makerspace)
        if request.state == MembershipRequest.State.REVOKED:
            # Already closed: a repeat (double-click, stale tab) changes nothing, so it
            # must not append a second `membership.revoked` entry for the same row.
            return request
        if request.state == MembershipRequest.State.ACTIVE and request.user_id:
            membership = MakerspaceMembership.objects.filter(makerspace=makerspace, user=request.user).first()
            if membership:
                revoke_membership(actor, membership, reason)
        return _revoke_request_row(actor, makerspace, request, reason)


def _revoke_request_row(actor, makerspace, request, reason=""):
    previous_state = request.state
    request.state = MembershipRequest.State.REVOKED
    request.decided_by = actor
    request.decided_at = timezone.now()
    request.decision_note = reason or request.decision_note
    request.save(update_fields=["state", "decided_by", "decided_at", "decision_note", "updated_at"])
    audit.record(
        actor, "membership.revoked", makerspace=makerspace, target=request,
        meta={"before": {"state": previous_state}, "after": {"state": request.state}},
    )
    return request

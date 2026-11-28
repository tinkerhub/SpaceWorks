"""Who may come back, and when an invitation has really been accepted.

Split out of `membership_services.py`, which sits at the ~300-line ceiling. Both rules
are read under the makerspace row lock by the services that act on them.
"""

from rest_framework.exceptions import ValidationError

from apps.makerspaces.models import MakerspaceMembership, MembershipRequest


def staff_revoked(makerspace, user):
    """Whether staff (not the member) ended this person's membership here.

    There is no self-leave path today, so every revoked row is a staff decision; the
    `revoked_by` comparison keeps a future "leave this makerspace" from locking a member
    out of their own space. A revoked row whose revoker was since deleted (`SET_NULL`)
    still counts as staff-revoked: the decision stands even if its author is gone.
    """
    return MakerspaceMembership.objects.filter(
        makerspace=makerspace, user=user, status="revoked",
    ).exclude(revoked_by_id=user.pk).exists()


def invitation_claimed(request):
    """Whether the invitee accepted this invitation (join requests are always "claimed").

    `requested_by` is the durable marker `_activate_membership(source="claim")` writes.
    Invitations claimed before that marker existed carry only the append-only
    `membership.invitation_claimed` audit entry, so that is honoured too -- without it an
    invitation the invitee DID accept before the upgrade could never be approved.
    """
    if request.kind != MembershipRequest.Kind.INVITE:
        return True
    if request.user_id is not None and request.requested_by_id == request.user_id:
        return True
    from apps.audit.models import AuditLog

    return AuditLog.objects.filter(
        action="membership.invitation_claimed",
        target_type=MembershipRequest._meta.label_lower,
        target_id=str(request.pk),
    ).exists()


def require_invitation_claimed(request):
    """Refuse approving an invitation its invitee has not accepted -- staff roles included.

    One deliberate exception, the pre-existing self-host escape hatch: an invitee whose
    account email is UNVERIFIED cannot claim at all (discovery lists invitations only to
    verified addresses, and a deployment without SMTP can never verify one), so the
    manager's approval is the only way in and stays allowed. That is a manager vouching
    for a person in front of them, the same trust a walk-in record rests on.
    """
    if request.user_id is not None and request.user.email_verified_at is None:
        return
    if not invitation_claimed(request):
        raise ValidationError(
            {"detail": "Waiting for the invitee to accept this invitation."},
            code="invitation_not_accepted",
        )


def refuse_join_while_invited(makerspace, user, email):
    """A person with an unaccepted invitation accepts it rather than joining around it.

    Joining past it either failed on the open-request email constraint (request-to-join
    spaces) or silently consumed it as plain Member, dropping the role it carried (open
    spaces). Either way the right action is the invitation's own Accept.
    """
    if MembershipRequest.objects.filter(
        makerspace=makerspace,
        kind=MembershipRequest.Kind.INVITE,
        state=MembershipRequest.State.INVITED,
        invite_email=email,
        requested_by__isnull=True,
    ).exists():
        raise ValidationError(
            {"detail": "You have an invitation to this makerspace. Accept the invitation instead."},
            code="invitation_pending",
        )

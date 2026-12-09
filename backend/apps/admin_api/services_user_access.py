from dataclasses import dataclass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.crypto import get_random_string
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.accounts import rbac
from apps.accounts.models import User
from apps.accounts.principal_guards import (
    refuse_anonymous_requester_access_mutation,
    refuse_anonymous_requester_credential,
)
from apps.admin_api.permissions import (
    active_user,
    hidden_space_manager_reset_break_glass,
    require_user_access_mutation,
)
from apps.audit import services as audit
from apps.makerspaces import limits
from apps.makerspaces.models import Makerspace, MakerspaceMembership


@dataclass(frozen=True)
class PasswordResetResult:
    user: User
    temporary_password: str


@transaction.atomic
def change_user_access(actor, target_pk, status=None, reason="", *, data=None):
    if not active_user(actor) or not (actor.is_superuser or actor.role == User.Role.SUPERADMIN):
        raise PermissionDenied("Superadmin access is required.")
    restoring = data is None and status == User.AccessStatus.ACTIVE
    locked_makerspaces = _lock_restore_makerspaces(target_pk) if restoring else set()
    target = User.objects.select_for_update(no_key=True).filter(pk=target_pk).first()
    if target is None:
        raise NotFound()
    require_user_access_mutation(actor, target)
    refuse_anonymous_requester_access_mutation(target)
    if data is not None:
        from apps.admin_api.serializers_users import RestrictUserSerializer

        serializer = RestrictUserSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        status = serializer.validated_data["status"]
        reason = serializer.validated_data["reason"]
    previous = target.access_status
    reason_changed = target.restriction_reason != reason
    if previous == status and not reason_changed:
        return target
    memberships = list(target.makerspace_memberships.select_related("makerspace").order_by("makerspace_id"))
    if restoring and previous != status and target.is_active:
        if any(row.makerspace_id not in locked_makerspaces for row in memberships):
            raise ValidationError(
                {"detail": "The user's makerspace memberships changed. Retry restoring access."},
                code="memberships_changed",
            )
        for membership in memberships:
            limits.check_quota(membership.makerspace, "staff", adding=1, lock=False)
    target.access_status = status
    target.restriction_reason = reason
    target.save(update_fields=["access_status", "restriction_reason"])
    audit.record(
        actor, "user.access_restored" if restoring else "user.access_restricted",
        makerspace=memberships[0].makerspace if len(memberships) == 1 else None,
        target=target,
        meta={
            "before": {"status": previous},
            "after": {"status": status},
            "status": status,
            "reason_changed": reason_changed,
        },
    )
    return target


def _lock_restore_makerspaces(target_pk):
    # Returns and other member workflows lock the makerspace before the user.
    ids = MakerspaceMembership.objects.filter(user_id=target_pk).values("makerspace_id")
    return set(
        Makerspace.objects.filter(pk__in=ids)
        .order_by("pk")
        .select_for_update(no_key=True)
        .values_list("pk", flat=True)
    )


def reset_user_password(actor, target_pk, password=None, data=None):
    if not active_user(actor):
        raise PermissionDenied("Active staff access is required.")
    is_superadmin = actor.is_superuser or actor.role == User.Role.SUPERADMIN
    target = _target_for_reset(actor, target_pk, is_superadmin)
    _require_password_reset_authority(actor, target, is_superadmin)
    if is_superadmin:
        hidden_space_manager_reset_break_glass(target)

    if data is not None:
        from apps.admin_api.serializers_users import ResetPasswordRequestSerializer

        serializer = ResetPasswordRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        password = serializer.validated_data.get("password")

    temporary_password = _validated_or_generated_password(password, target)
    with transaction.atomic():
        # Recheck the target's account and assigned authority before the credential write.
        target = User.objects.select_for_update().get(pk=target.pk)
        _require_password_reset_authority(actor, target, is_superadmin)
        break_glass_password_reset = is_superadmin and hidden_space_manager_reset_break_glass(target)
        target.set_password(temporary_password)
        target.must_change_password = True
        target.save(update_fields=["password", "must_change_password"])

    from apps.accounts.services_tokens import blacklist_outstanding_tokens

    blacklist_outstanding_tokens(target)
    audit.record(
        actor,
        (
            "superadmin.break_glass_space_manager_password_reset"
            if break_glass_password_reset
            else "user.password_reset"
        ),
        target=target,
        meta={"by_superadmin": is_superadmin},
    )
    return PasswordResetResult(user=target, temporary_password=temporary_password)


def _target_for_reset(actor, pk, is_superadmin):
    if is_superadmin:
        return get_object_or_404(User, pk=pk)
    scope = rbac.makerspaces_for_action(actor, rbac.Action.MANAGE_MAKERSPACE)
    base = User.objects.all()
    if scope is not rbac.ALL:
        base = base.filter(makerspace_memberships__makerspace_id__in=scope).distinct()
    return get_object_or_404(base, pk=pk)


def can_reset_user_password(actor, target, *, managed_scope=None):
    if not active_user(actor):
        return False
    try:
        _require_password_reset_authority(
            actor, target, actor.is_superuser or actor.role == User.Role.SUPERADMIN,
            managed_scope=managed_scope,
        )
    except (PermissionDenied, ValidationError):
        return False
    return True


def _require_password_reset_authority(actor, target, is_superadmin, *, managed_scope=None):
    if target.pk == actor.pk:
        raise ValidationError({"detail": "Use Change password to change your own password."})
    if target.is_superuser or target.role == User.Role.SUPERADMIN:
        raise PermissionDenied("Cannot reset a superadmin's password here.")
    refuse_anonymous_requester_credential(target)
    # A walk-in is a person record staff typed at the counter, not an account, and this
    # service HANDS BACK a usable temporary password -- so without this it is a one-click
    # way to turn one into a login, available to any space manager in the makerspace and
    # strictly easier than the forgot-password route the `is_walk_in` flag was added to
    # close. Refused in the shared service rather than the view, because the Django admin
    # action calls it too and a check in one place would leave the other open. Turning a
    # walk-in into an account is a `MANAGE_MAKERSPACE` decision about identity, not a
    # password operation; the person should sign up and be invited.
    if target.is_walk_in:
        raise PermissionDenied(
            "This is a walk-in record, not an account. It has no password to reset."
        )

    _require_non_superadmin_reset_scope(actor, target, is_superadmin, managed_scope=managed_scope)


def _require_non_superadmin_reset_scope(actor, target, is_superadmin, *, managed_scope=None):
    if is_superadmin:
        return
    target_ms = set(MakerspaceMembership.objects.filter(user=target).values_list("makerspace_id", flat=True))
    if not target_ms:
        raise PermissionDenied("You can only reset staff in your makerspaces.")
    scope = managed_scope if managed_scope is not None else rbac.makerspaces_for_action(actor, rbac.Action.MANAGE_MAKERSPACE)
    if scope is not rbac.ALL and not target_ms.issubset(scope):
        raise PermissionDenied("This user also belongs to a makerspace outside your authority.")
    if rbac.has_assigned_makerspace_management(target, target_ms):
        raise PermissionDenied("Cannot reset another Space Manager's password.")


def _validated_or_generated_password(password, target):
    if password:
        try:
            validate_password(password, user=target)
        except DjangoValidationError as exc:
            raise ValidationError({"password": list(exc.messages)}) from exc
        return password
    for _ in range(5):
        candidate = get_random_string(12)
        try:
            validate_password(candidate, user=target)
            return candidate
        except DjangoValidationError:
            continue
    return get_random_string(16)

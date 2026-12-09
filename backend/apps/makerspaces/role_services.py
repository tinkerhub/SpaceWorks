"""Locked, audited mutations for per-makerspace roles."""

from django.db import transaction
from django.utils.text import slugify
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts import rbac
from apps.accounts.models import User
from apps.audit import services as audit
from apps.makerspaces import limits
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.makerspaces.role_organization_authority import _locked_organization_actions


class RoleConflict(Exception):
    """A role cannot be deleted (protected, or still assigned to a membership).

    Plain exception (not a DRF APIException) so the project's
    ``workflow_exception_handler`` maps it to the structured ``{detail, code}``
    body via ``_EXCEPTION_MAP`` instead of DRF's bare ``{detail}`` default."""


def _superadmin(actor):
    return actor.is_superuser or actor.role == User.Role.SUPERADMIN


def _locked_actor_actions(actor, makerspace):
    if not actor or not User.objects.filter(
        pk=actor.pk, is_active=True, access_status=User.AccessStatus.ACTIVE,
        is_tenant_dump_stub=False,
    ).exists():
        return set()
    membership = (
        MakerspaceMembership.objects.select_for_update(of=("self",))
        .select_related("assigned_role")
        .filter(makerspace=makerspace, user=actor, status="active")
        .first()
    )
    if membership and membership.assigned_role_id:
        membership.assigned_role = MakerspaceRole.objects.select_for_update().get(
            pk=membership.assigned_role_id
        )
    if _superadmin(actor) and makerspace.superadmin_access_enabled:
        return set(rbac.ROLE_GRANTABLE_ACTIONS)
    return rbac.actions_for_membership(membership) | _locked_organization_actions(
        actor, makerspace
    )


def _clean_actions(actions):
    if not isinstance(actions, list) or any(not isinstance(item, str) for item in actions):
        raise ValidationError({"granted_actions": "Use a list of action values."})
    values = set(actions)
    if values & rbac.ROLE_FORBIDDEN_ACTIONS:
        raise ValidationError(
            {"granted_actions": "This action cannot be granted to a makerspace role."}
        )
    unknown = values - rbac.ALL_ACTIONS
    if unknown:
        raise ValidationError({"granted_actions": "Unknown action value."})
    return values


def _validate_actions(actor, makerspace, actions, role=None):
    values = _clean_actions(actions)
    if rbac.Action.MANAGE_PRINTING in values:
        raise ValidationError({"granted_actions": (
            "Use manage_machines plus Machine scope instead of manage_printing. "
            "Personal machine types require a machine-capable role."
        )})
    is_superadmin = _superadmin(actor)
    actor_actions = _locked_actor_actions(actor, makerspace)
    if rbac.Action.MANAGE_MAKERSPACE not in actor_actions:
        raise PermissionDenied()
    if not is_superadmin:
        ceiling = actor_actions - {rbac.Action.MANAGE_MAKERSPACE}
        if not values <= ceiling:
            raise PermissionDenied()
    if role and role.legacy_role == MakerspaceMembership.Role.SPACE_MANAGER:
        if rbac.Action.MANAGE_MAKERSPACE not in values:
            raise ValidationError(
                {"granted_actions": "The Space Manager role must retain manage_makerspace."}
            )
    # No Guest Admin ceiling any more: migration 0052 retired it as a built-in, so the
    # handover role is an ordinary custom role and is bounded by the general rule above --
    # you cannot grant an action you do not hold yourself. `rbac.HANDOUT_ACTIONS` survives
    # as the definition of "handover-only" for `is_handout_only`, which decides what the
    # console shows such a staffer; it is no longer a cap on what any role may hold.
    return sorted(values)


def require_membership_manager(actor, makerspace):
    """Check live management authority under the makerspace's mutation lock."""
    if rbac.Action.MANAGE_MAKERSPACE not in _locked_actor_actions(actor, makerspace):
        raise PermissionDenied()


def can_assign_role(actor, makerspace, role, target_membership=None):
    """Raise on a role assignment that would let a local manager escalate."""
    if role.makerspace_id != makerspace.id:
        raise PermissionDenied()
    actions = _clean_actions(role.granted_actions)
    actor_actions = _locked_actor_actions(actor, makerspace)
    if rbac.Action.MANAGE_MAKERSPACE not in actor_actions:
        raise PermissionDenied()
    if _superadmin(actor):
        return True
    if target_membership and rbac.Action.MANAGE_MAKERSPACE in rbac.actions_for_membership(target_membership):
        raise PermissionDenied()
    if rbac.Action.MANAGE_MAKERSPACE in actions or not actions <= (
        actor_actions - {rbac.Action.MANAGE_MAKERSPACE}
    ):
        raise PermissionDenied()
    return True


def assign_role(*, makerspace, actor, membership, role):
    """Atomically assign a makerspace role and preserve the legacy role mirror."""
    if role.makerspace_id != makerspace.id or membership.makerspace_id != makerspace.id:
        raise PermissionDenied()
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update().get(pk=makerspace.pk)
        role = MakerspaceRole.objects.select_for_update().get(
            pk=role.pk, makerspace=makerspace
        )
        membership = (
            MakerspaceMembership.objects.select_for_update(of=("self",))
            .select_related("assigned_role")
            .get(pk=membership.pk)
        )
        if membership.makerspace_id != makerspace.id:
            raise PermissionDenied()
        can_assign_role(actor, makerspace, role, target_membership=membership)
        if membership.status != "active":
            raise ValidationError({"detail": "Only active memberships can change role."})
        old_role_id = membership.assigned_role_id
        old_legacy_role = membership.role
        legacy_role = role.legacy_role or MakerspaceMembership.Role.CUSTOM
        if old_role_id == role.pk and old_legacy_role == legacy_role:
            return membership
        membership.assigned_role = role
        membership.role = legacy_role
        membership.save(update_fields=["assigned_role", "role"])
        audit.record(
            actor,
            "staff.role_assigned",
            makerspace=makerspace,
            target=membership.user,
            meta={
                "membership_id": membership.id,
                "old_role_id": old_role_id,
                "new_role_id": role.id,
                "new_role_slug": role.slug,
                "before": {"assigned_role_id": old_role_id, "legacy_role": old_legacy_role},
                "after": {"assigned_role_id": role.pk, "legacy_role": legacy_role},
            },
        )
        return membership


def _slug_for(makerspace, name, role_id=None):
    root = slugify(name)[:72] or "role"
    slug, suffix = root, 2
    query = MakerspaceRole.objects.filter(makerspace=makerspace)
    if role_id:
        query = query.exclude(pk=role_id)
    while query.filter(slug__iexact=slug).exists():
        slug = f"{root[: 80 - len(str(suffix)) - 1]}-{suffix}"
        suffix += 1
    return slug


def create_role(*, makerspace, actor, name, granted_actions):
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update().get(pk=makerspace.pk)
        actions = _validate_actions(actor, makerspace, granted_actions)
        if MakerspaceRole.objects.filter(makerspace=makerspace, name__iexact=name.strip()).exists():
            raise ValidationError({"name": "A role with this name already exists."})
        limits.check_quota(makerspace, "custom_roles", adding=1)
        role = MakerspaceRole.objects.create(
            makerspace=makerspace, name=name, slug=_slug_for(makerspace, name), granted_actions=actions
        )
        after = _role_snapshot(role)
        audit.record(actor, "role.created", makerspace=makerspace, target=role,
                     meta={"id": role.id, **after, "before": None, "after": after})
        return role


def _role_snapshot(role):
    return {"name": role.name, "slug": role.slug, "granted_actions": sorted(role.granted_actions)}


def _is_protected_member_role(role):
    return role.is_protected and role.slug == "member"


def update_role(*, makerspace, role, actor, name=None, granted_actions=None):
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update().get(pk=makerspace.pk)
        role = MakerspaceRole.objects.select_for_update().get(pk=role.pk, makerspace=makerspace)
        # A rename still requires management but intentionally does not revalidate grants.
        actor_actions = _locked_actor_actions(actor, makerspace)
        if rbac.Action.MANAGE_MAKERSPACE not in actor_actions:
            raise PermissionDenied()
        before = _role_snapshot(role)
        changes, old_actions = [], set(role.granted_actions)
        if _is_protected_member_role(role) and (
            (name is not None and name.strip() != role.name)
            or (granted_actions is not None and set(granted_actions) != old_actions)
        ):
            # Its slug is how invitations, referrals, open joins and tenant migration find
            # the community role, and "grants no actions" is what makes an invitation a
            # community one -- renaming or granting it actions would silently turn every
            # member into staff. A no-op PATCH echoing the current values stays allowed.
            raise RoleConflict(
                "The protected Member role cannot be renamed or have its actions changed."
            )
        if name is not None and name.strip() != role.name:
            if MakerspaceRole.objects.filter(makerspace=makerspace, name__iexact=name.strip()).exclude(pk=role.pk).exists():
                raise ValidationError({"name": "A role with this name already exists."})
            role.name, role.slug = name, _slug_for(makerspace, name, role.pk)
            changes.append("name")
        if granted_actions is not None:
            role.granted_actions = _validate_actions(actor, makerspace, granted_actions, role)
            if (
                set(role.granted_actions) != old_actions
                and rbac.Action.MANAGE_MAKERSPACE in old_actions
                and not _superadmin(actor)
            ):
                # Every holder of a manager-level role shares it: a local manager narrowing
                # it (or stripping manage_makerspace) would demote their co-managers. Same
                # rule as the Space Manager guard in `_validate_actions`.
                raise PermissionDenied("Only a superadmin can change a makerspace manager role.")
            if set(role.granted_actions) != old_actions:
                changes.append("granted_actions")
        if changes:
            role.save()
            audit.record(actor, "role.updated", makerspace=makerspace, target=role, meta={
                "changed_fields": changes,
                "before": before, "after": _role_snapshot(role),
                "added_actions": sorted(set(role.granted_actions) - old_actions),
                "removed_actions": sorted(old_actions - set(role.granted_actions)),
            })
        return role


def delete_role(*, makerspace, role, actor):
    with transaction.atomic():
        makerspace = Makerspace.objects.select_for_update().get(pk=makerspace.pk)
        role = MakerspaceRole.objects.select_for_update().get(pk=role.pk, makerspace=makerspace)
        actor_actions = _locked_actor_actions(actor, makerspace)
        if rbac.Action.MANAGE_MAKERSPACE not in actor_actions:
            raise PermissionDenied()
        if role.is_protected or MakerspaceMembership.objects.filter(assigned_role=role).exists():
            raise RoleConflict()
        before = _role_snapshot(role)
        audit.record(actor, "role.deleted", makerspace=makerspace, target=role,
                     meta={"id": role.id, **before, "before": before, "after": None})
        role.delete()

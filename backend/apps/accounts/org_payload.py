"""Batched projection of organization authority into the auth payload."""

import logging

from apps.accounts import rbac
from apps.accounts.models import User


def membership_makerspace_entry(
    membership,
    *,
    actions,
    can_configure_machine_types,
    is_machine_only,
    can_see_machines,
):
    """Serialize one real membership while preserving its identity semantics."""
    assigned_role = membership.assigned_role
    role_name = (
        assigned_role.name
        if membership.assigned_role_id is not None
        else _legacy_role_name(membership.role)
    )
    role_slug = (
        assigned_role.slug
        if membership.assigned_role_id is not None
        else membership.role
    )
    return {
        "id": membership.makerspace_id,
        "slug": membership.makerspace.slug,
        "role": membership.role,
        "role_id": membership.assigned_role_id,
        "role_name": role_name,
        "role_slug": role_slug,
        "actions": actions,
        "can_configure_machine_types": can_configure_machine_types,
        "is_machine_only": is_machine_only,
        "can_see_machines": can_see_machines,
        "can_refer": membership.can_refer,
        "can_verify": membership.can_verify,
        "verified_at": membership.verified_at,
        "referrals_enabled": membership.makerspace.referrals_enabled,
        # select_related caches a missing reverse one-to-one as absent, so this never queries.
        "currency": _currency(getattr(getattr(membership.makerspace, "payment_settings", None), "default_currency", None)),
        "source": "membership",
    }


def _currency(code):
    """The makerspace's lowercase ISO currency, or the payment-settings default with no row.

    Carried on the auth payload so every staff member can label prices, not only those
    allowed to read the payment settings themselves.
    """
    from apps.payments.models import MakerspacePaymentSettings

    return code or MakerspacePaymentSettings._meta.get_field("default_currency").default


def _legacy_role_name(role):
    from apps.makerspaces.models import MakerspaceMembership

    try:
        return MakerspaceMembership.Role(role).label
    except ValueError:
        return role.replace("_", " ").title()


def organization_makerspace_entries(user, *, makerspace_ids=None):
    """Return one payload entry per makerspace reached by organization grants.

    The join is intentionally one query regardless of the number of organizations
    or linked makerspaces. Callers merge these rows with already-loaded local
    memberships, avoiding an ``effective_actions`` query per makerspace.
    """
    if user.is_superuser or user.role == User.Role.SUPERADMIN:
        return {}
    rows = (
        rbac._organization_authority_memberships(
            user,
            makerspace_ids=makerspace_ids,
        )
        .values_list(
            "organization_id",
            "organization__name",
            "granted_actions",
            "organization__makerspace_links__makerspace_id",
            "organization__makerspace_links__makerspace__slug",
            "organization__makerspace_links__makerspace__referrals_enabled",
            "organization__makerspace_links__makerspace__payment_settings__default_currency",
        )
        .order_by(
            "organization__name",
            "organization_id",
            "organization__makerspace_links__makerspace_id",
        )
    )
    entries = {}
    for _organization_id, name, value, space_id, slug, referrals_enabled, currency in rows:
        if not isinstance(value, list):
            logging.getLogger(__name__).warning(
                "Ignoring malformed granted actions on an organization membership."
            )
            continue
        actions = rbac.expand_implied_actions({
            action
            for action in value
            if (
                isinstance(action, str)
                and action in rbac.ORGANIZATION_GRANTABLE_ACTIONS
            )
        })
        if not actions:
            continue
        entry = entries.setdefault(
            space_id,
            {
                "id": space_id,
                "slug": slug,
                "role": None,
                "role_id": None,
                "role_name": name,
                "role_slug": None,
                "actions": set(),
                "can_configure_machine_types": False,
                "is_machine_only": False,
                # Every machine surface reads a LOCAL role or operator row; an
                # organization grant alone never reaches one (`can_see_machines`).
                "can_see_machines": False,
                "can_refer": False,
                "can_verify": False,
                "verified_at": None,
                "referrals_enabled": referrals_enabled,
                "currency": _currency(currency),
                "source": "organization",
            },
        )
        entry["actions"].update(actions)

    for entry in entries.values():
        entry["actions"] = sorted(entry["actions"])
    return entries


def organization_console_entries(user):
    """The organizations whose staff-console pages this user may be offered.

    One query, whatever the number of organizations. An entry appears only when the
    membership is active in an active organization AND confers something the console
    can show: governance (profile / invitations / members) or event-organizer authority
    (the "Organized events" list). A plain org member with neither gets no entry, so
    ordinary staff see no new navigation. Superadmins get none either -- they administer
    organizations in /control/, and every organization is "theirs".

    Navigation only, never authority: every org endpoint re-checks governance and the
    organizer predicate server-side.
    """
    if user.is_superuser or user.role == User.Role.SUPERADMIN:
        return []
    from apps.organizations.governance import GOVERNANCE_ACTIONS
    from apps.organizations.models import OrganizationMembership

    organizer_grants = (
        rbac.actions_satisfying(rbac.Action.MANAGE_EVENTS) & rbac.ORGANIZATION_GRANTABLE_ACTIONS
    )
    rows = (
        OrganizationMembership.objects.filter(
            user=user,
            status=OrganizationMembership.Status.ACTIVE,
            organization__is_active=True,
        )
        .values_list(
            "organization_id", "organization__name", "organization__slug",
            "governance_actions", "granted_actions",
        )
        .order_by("organization__name", "organization_id")
    )
    entries = []
    for organization_id, name, slug, governance, granted in rows:
        governance = governance if isinstance(governance, list) else []
        granted = granted if isinstance(granted, list) else []
        governance_actions = sorted(
            {action for action in governance if isinstance(action, str) and action in GOVERNANCE_ACTIONS}
        )
        organizes_events = any(
            isinstance(action, str) and action in organizer_grants for action in granted
        )
        if not governance_actions and not organizes_events:
            continue
        entries.append({
            "id": organization_id,
            "name": name,
            "slug": slug,
            "governance_actions": governance_actions,
            "organizes_events": organizes_events,
        })
    return entries

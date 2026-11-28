"""Batched, row-level twins of the machine access checks, for the auth payload.

``/auth/me`` and ``/auth/login`` already hold every membership row, so asking
``access.can_see_machines`` once per makerspace would put an N+1 behind both. These
helpers answer the same questions from the loaded rows plus a fixed number of queries,
and must stay in step with the per-actor functions they mirror.
"""

from apps.accounts import rbac
from apps.accounts.models import User
from apps.accounts.rbac import Action

from .models import MachineOperator, MachineType
from .role_scope_resolution import EXEMPT, NOTHING


def stores_directly(membership, action):
    """Whether the membership's ROLE stores ``action`` outright, not by implication.

    The loaded-row twin of ``role_scope.role_grants_directly``. ``MANAGE_MACHINES``
    implies ``MANAGE_PRINTING``, so only the stored grant can tell a genuine type
    manager from a machine-scoped role.
    """
    if membership.status != "active":
        return False
    if membership.assigned_role_id is None:
        return action in rbac._MEMBERSHIP_ROLE_ACTIONS.get(membership.role, ())
    role = membership.assigned_role
    if role is None or role.makerspace_id != membership.makerspace_id:
        return False
    granted = role.granted_actions if isinstance(role.granted_actions, list) else []
    return action in granted


def machines_visible(user, memberships, *, actions_for, unrestricted, scopes):
    """Membership pk -> ``access.can_see_machines`` for that row. Two queries in all.

    ``actions_for(m)`` is the row's effective action list, ``unrestricted(m)`` whether a
    superadmin's global grant applies in that space, and ``scopes`` the batched
    ``role_scope.manage_scopes_for_memberships`` answer. A Machine Manager whose role is
    linked to nothing gets False here exactly as the server refuses the machine list,
    so the console omits a tab whose every request would 403.
    """
    memberships = list(memberships)
    superadmin = user.is_superuser or user.role == User.Role.SUPERADMIN
    managing = set(
        MachineType.objects.exclude(managing_action="").values_list("managing_action", flat=True)
    )
    operator_spaces = set(
        MachineOperator.objects.filter(
            user=user, machine__makerspace_id__in={m.makerspace_id for m in memberships}
        ).values_list("machine__makerspace_id", flat=True)
    )
    # `access.is_active_member`: a live account as well as an active membership row.
    live_account = (
        user.is_active
        and not user.is_tenant_dump_stub
        and user.access_status == User.AccessStatus.ACTIVE
    )

    def visible(m):
        if unrestricted(m):
            return True
        if m.status != "active":
            return False
        actions = set(actions_for(m))
        if Action.MANAGE_MACHINES in actions:
            scope = scopes.get(m.pk, NOTHING)
            if scope is EXEMPT or any(scope):
                return True
        # Tier 2 needs the managing action granted DIRECTLY. A hidden-space superadmin's
        # `grants_directly` reads the membership's effective actions instead of the row.
        for action in managing & actions:
            if superadmin or stores_directly(m, action):
                return True
        return live_account and m.makerspace_id in operator_spaces

    return {m.pk: visible(m) for m in memberships}

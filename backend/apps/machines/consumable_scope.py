"""Compatibility and change-authority predicates for machine consumable pools."""

from django.db.models import Q

__all__ = (
    "can_change_pool",
    "can_manage_type_pools",
    "pool_serves_machine",
    "pools_for_machine_q",
)


def pool_serves_machine(pool, machine) -> bool:
    """Return whether the pool belongs to the machine's tenant and scope."""
    return pool.makerspace_id == machine.makerspace_id and (
        pool.machine_id == machine.pk
        or (
            pool.machine_id is None
            and pool.machine_type_id == machine.machine_type_id
        )
        or (pool.machine_id is None and pool.machine_type_id is None)
    )


def pools_for_machine_q(machine) -> Q:
    """Return the queryset form of :func:`pool_serves_machine`."""
    return Q(makerspace_id=machine.makerspace_id) & (
        Q(machine_id=machine.pk)
        | Q(machine__isnull=True, machine_type_id=machine.machine_type_id)
        | Q(machine__isnull=True, machine_type__isnull=True)
    )


def can_manage_type_pools(actor, makerspace_id, machine_type) -> bool:
    """Whether the actor may create or change TYPE-WIDE stock for ``machine_type``.

    A type-wide pool is stock for every machine of the type, so it needs the same whole-type
    authority as registering a machine of it (`access.can_create_machine`): a type link, a
    space manager, or a direct type manager. A link to ONE machine of the type is enough to
    read the pool and draw from it for that machine, never to change it. The staff pool
    endpoints refuse on this and the console hides the matching controls from it, so the
    two cannot drift.
    """
    from .access import can_create_machine

    return can_create_machine(actor, makerspace_id, machine_type)


def can_change_pool(actor, pool, cache=None) -> bool:
    """Whether the actor may correct, restock or re-publish a pool it can already see.

    Only type-wide pools add a rule; machine-specific and makerspace-shared pools follow
    the pool list's own scoping. ``cache`` memoizes per type for list serialization.
    """
    if pool.machine_id is not None or pool.machine_type_id is None:
        return True
    key = (pool.makerspace_id, pool.machine_type_id)
    if cache is not None and key in cache:
        return cache[key]
    allowed = can_manage_type_pools(actor, pool.makerspace_id, pool.machine_type)
    if cache is not None:
        cache[key] = allowed
    return allowed

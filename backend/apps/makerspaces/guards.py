from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from apps.makerspaces.models import Makerspace
from apps.makerspaces.module_registry import module_available
from apps.makerspaces.platform import feature_enabled, module_enabled


def require_module(makerspace_or_id, module_key):
    makerspace = (
        makerspace_or_id
        if isinstance(makerspace_or_id, Makerspace)
        else get_object_or_404(Makerspace, pk=makerspace_or_id)
    )
    if not module_enabled(makerspace, module_key):
        raise ValidationError({"module": f"{module_key} is disabled for this makerspace."})
    return makerspace


def require_module_for_servable(makerspace, module_key):
    """Check capability after a canonical servable lookup without querying it twice."""
    if not isinstance(makerspace, Makerspace):
        raise TypeError("A servability-checked Makerspace instance is required.")
    if (
        module_key not in set(makerspace.enabled_modules or [])
        or not module_available(module_key)
    ):
        raise ValidationError({"module": f"{module_key} is disabled for this makerspace."})
    return makerspace


def require_module_locked(makerspace_or_id, module_key, *, no_key=False):
    """Re-check a module gate while holding the makerspace row lock (plan A8).

    `require_module` at the view boundary reads an unlocked row, so a concurrent
    uninstall can commit in the window between that check and the create -- leaving
    behind a row belonging to a module that is now off. Validating on the disable
    side instead does not help: it loses the same race from the other end.

    Every `module_install` mutation takes `select_for_update` on the makerspace, so
    taking the same lock here serializes creators against disablers, exactly the way
    `check_quota` serializes creators against each other. Call this **inside** the
    creation service's `transaction.atomic()`, next to the quota check, so both
    share one lock and one ordering.

    Queue writers use ``no_key=True`` so concurrent job audit foreign-key checks
    can finish. This still conflicts with module-install configuration writes.
    """
    pk = makerspace_or_id.pk if isinstance(makerspace_or_id, Makerspace) else makerspace_or_id
    locked = Makerspace.objects.select_for_update(no_key=no_key).get(pk=pk)
    if not module_enabled(locked, module_key):
        raise ValidationError({"module": f"{module_key} is disabled for this makerspace."})
    return locked


def require_module_locked_for_all(makerspace_ids, module_key):
    """`require_module_locked` for a mutation spanning makerspaces (source + destination).

    Rows are locked in ascending primary-key order, so two concurrent cross-space
    mutations in opposite directions cannot deadlock on each other's makerspace row.
    """
    ids = sorted({int(pk) for pk in makerspace_ids})
    locked = list(Makerspace.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    if len(locked) != len(ids) or not all(module_enabled(row, module_key) for row in locked):
        raise ValidationError({"module": f"{module_key} is disabled for this makerspace."})
    return locked


def require_feature(makerspace_or_id, feature_key):
    makerspace = (
        makerspace_or_id
        if isinstance(makerspace_or_id, Makerspace)
        else get_object_or_404(Makerspace, pk=makerspace_or_id)
    )
    if not feature_enabled(makerspace, feature_key):
        raise ValidationError({"feature": f"{feature_key} is disabled for this makerspace."})
    return makerspace


def require_feature_locked(makerspace_or_id, feature_key, *, no_key=False):
    """Re-check a feature gate while holding the makerspace row lock."""
    pk = makerspace_or_id.pk if isinstance(makerspace_or_id, Makerspace) else makerspace_or_id
    locked = Makerspace.objects.select_for_update(no_key=no_key).get(pk=pk)
    if not feature_enabled(locked, feature_key):
        raise ValidationError({"feature": f"{feature_key} is disabled for this makerspace."})
    return locked


def require_member_self_service(makerspace):
    """Gate a member's own presence check-in and waiver read/accept.

    Both are community self-service and belong to the `membership` module -- with one
    consumer outside it: public self-checkout (`inventory.self_checkout`) still calls
    `require_active_member_presence`, which needs an accepted waiver and an open
    session, on a space whose community module is off. Refusing them there would make
    every self-checkout refuse forever, so the feature keeps them reachable. With
    neither on, nothing reads a session or a member acceptance, and the surfaces close.

    Staff-side waiver publishing and witnessed acceptance are core liability controls
    and are NOT routed through here.
    """
    if module_enabled(makerspace, "membership") or feature_enabled(
        makerspace, "inventory.self_checkout"
    ):
        return makerspace
    raise ValidationError({"module": "membership is disabled for this makerspace."})

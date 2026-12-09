"""Resolve one upstream check-in entry to a stable local principal.

Minting a `User` from an UNAUTHENTICATED public roster is a real widening of
`walk_in_services.create_person_record`, whose docstring describes a front-desk form
held by staff with `ISSUE_DIRECT_LOAN`. Three bounds keep it proportionate:

1. Only an entry that already passed the full eligibility gate reaches here.
2. Resolution is idempotent per (makerspace, mid), so repeat submissions reuse one
   row rather than minting.
3. The upstream roster is the ceiling on how many principals can ever exist -- a bot
   cannot invent people, only replay ones who are physically checked in.

The principal is a WALK-IN record (`is_walk_in=True`, unusable password). That marker
already blocks every credential-recovery path, and `transition_services` already
handles such a record later claiming a real account, so nothing new is invented here.
"""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.checkin.errors import denied
from apps.encryption.blind_index import active_generation, exact_hash

MODEL_LABEL = "checkin.CheckinIdentity"
FIELD_NAME = "mid"


def mid_hash(mid, *, makerspace_id, generation):
    """Domain-separated deterministic hash of the upstream mid.

    Uses the shared `exact_hash` primitive rather than a bespoke one so the mid is
    keyed, generation-scoped and makerspace-scoped exactly like every other exact
    index in the system. Scoping by makerspace means the same person at two
    makerspaces produces two unrelated hashes, so one tenant's rows cannot be
    correlated against another's.
    """
    return exact_hash(
        str(mid),
        generation=generation.generation,
        makerspace_id=makerspace_id,
        model_label=MODEL_LABEL,
        field_name=FIELD_NAME,
    )


def resolve_principal(
    makerspace, entry, *, allow_restricted=False, signed_in_user_id=None, verified_binding=None,
    verification_started_at=None, require_roster_proof=False,
):
    """The `CheckinIdentity` for this roster entry, creating it if needed.

    Returns the identity row. The caller reads `.user` for the principal.

    **Two lookup paths, because the keyed one needs a key.** With scoped-PII
    encryption ON, `mid` is an envelope on disk and cannot be queried, so lookup goes
    through the keyed `mid_exact_hash`. With it OFF -- which `ScopedPiiModelMixin.save`
    itself supports, and which a simple self-host may legitimately run -- there is no
    search-key generation at all, so `mid` is plaintext and is queried directly.
    Requiring a key we do not have would turn every submission into a 503 on a
    deployment that has simply not configured KMS.

    A conditional unique constraint covers each path, so neither is a race window.
    """
    digest, generation = _lookup_key(makerspace, entry)
    existing = _find(makerspace, entry, digest, generation)
    if existing is not None:
        return _refresh_existing(
            existing, entry, allow_restricted=allow_restricted, signed_in_user_id=signed_in_user_id,
            verified_binding=verified_binding, verification_started_at=verification_started_at,
            require_roster_proof=require_roster_proof,
        )

    try:
        with transaction.atomic():
            if verified_binding is not None:
                from apps.encryption.write_fence import assert_mapped_write_allowed

                assert_mapped_write_allowed(makerspace.pk)
                makerspace = _lock_verified_roster(
                    makerspace.pk, entry, verified_binding, verification_started_at,
                )
            return _create(makerspace, entry, digest, generation, verified_binding)
    except IntegrityError:
        # Two concurrent submissions from the same person race here. The unique
        # constraint is the arbiter rather than a lock, because the losing side has
        # nothing to undo -- it simply reads the row the winner wrote.
        existing = _find(makerspace, entry, digest, generation)
        if existing is None:
            raise
        return _refresh_existing(
            existing, entry, allow_restricted=allow_restricted, signed_in_user_id=signed_in_user_id,
            verified_binding=verified_binding, verification_started_at=verification_started_at,
            require_roster_proof=require_roster_proof,
        )


def find_existing(makerspace, entry):
    """Look up a verified roster identity without creating or refreshing it."""
    digest, generation = _lookup_key(makerspace, entry)
    return _find(makerspace, entry, digest, generation)


def _lookup_key(makerspace, entry):
    generation = _generation()
    digest = (
        mid_hash(entry.mid, makerspace_id=makerspace.id, generation=generation)
        if generation is not None
        else None
    )
    return digest, generation


def _generation():
    """The active search-key generation, or None when encryption is off."""
    if not settings.PII_ENCRYPTION_ENABLED:
        return None
    return active_generation()


def _find(makerspace, entry, digest, generation):
    from apps.checkin.models import CheckinIdentity

    queryset = CheckinIdentity.objects.select_related("user").filter(makerspace=makerspace)
    if generation is None:
        queryset = queryset.filter(mid=str(entry.mid), mid_exact_hash__isnull=True)
    else:
        queryset = queryset.filter(
            mid_exact_hash=digest, mid_hash_generation=generation
        )
    return queryset.first()


def _create(makerspace, entry, digest, generation, verified_binding):
    from apps.checkin.models import CheckinIdentity
    from apps.makerspaces.walk_in_services import create_person_record

    # No email and no phone: the roster carries neither, and inventing a placeholder
    # address would make the record look contactable when it is not.
    user = create_person_record(display_name=entry.name, email="", phone="")
    identity = CheckinIdentity(
        makerspace=makerspace,
        user=user,
        mid=str(entry.mid),
        mid_exact_hash=digest,
        mid_hash_generation=generation,
        roster_binding=verified_binding or "",
    )
    identity.save()
    audit.record(
        user, "checkin.principal_created", makerspace=makerspace, target=identity,
        meta={"before": {"exists": False}, "after": {"exists": True}},
    )
    return identity


def _refuse_unusable(identity, *, allow_restricted=False):
    """Keep a stable principal's accountability restrictions effective.

    A RESTRICTED person may still be resolved to give a tool back (`allow_restricted`):
    restriction exists to stop new borrowing, and refusing the return would only keep
    the hardware out longer. Suspended and deactivated records stay refused everywhere.
    """
    user = identity.user
    allowed = {User.AccessStatus.ACTIVE}
    if allow_restricted:
        allowed.add(User.AccessStatus.RESTRICTED)
    if not user.is_active or user.access_status not in allowed:
        raise denied(
            "checkin_access_restricted",
            "Your makerspace access is restricted. Contact makerspace staff.",
        )


@transaction.atomic
def _refresh_existing(
    identity, entry, *, allow_restricted, signed_in_user_id, verified_binding, verification_started_at,
    require_roster_proof,
):
    if verified_binding is not None:
        identity.makerspace = _lock_verified_roster(
            identity.makerspace_id, entry, verified_binding, verification_started_at,
        )
    identity.user = User.objects.select_for_update(no_key=True).get(pk=identity.user_id)
    _refuse_unusable(identity, allow_restricted=allow_restricted)
    if allow_restricted:
        from apps.hardware_requests.self_checkout_admission import has_outstanding_public_loan

        if has_outstanding_public_loan(identity.makerspace, identity.user):
            # A current roster match may settle an outstanding loan. Do not let
            # return admission update the name or bind the person to the new roster.
            return identity
    if verified_binding is not None:
        _require_compatible_history(identity, verified_binding, signed_in_user_id, require_roster_proof)
    require_principal_account(identity.user, signed_in_user_id)
    _refresh_display_name(identity, entry)
    _touch_last_seen(identity)
    return identity


def _lock_verified_roster(makerspace_id, entry, binding, started_at):
    from apps.checkin import verification
    from apps.hardware_requests.workflow_errors import InvalidTransition
    from apps.makerspaces.models import Makerspace
    from apps.makerspaces.request_access import checkin_requests_allowed

    makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace_id)
    if not checkin_requests_allowed(makerspace) or binding != verification.roster_binding(makerspace):
        raise InvalidTransition("Check-in settings changed. Reload the page and try again.")
    verification.require_eligible_entry(makerspace, entry)
    verification.require_current_roster_revision(makerspace, started_at)
    return makerspace


def _require_compatible_history(identity, binding, signed_in_user_id, require_roster_proof):
    from apps.checkin.verification import latest_roster_change
    from apps.hardware_requests.models import HardwareRequest

    if signed_in_user_id == identity.user_id and not identity.user.is_walk_in:
        return
    revised_at = latest_roster_change(identity.makerspace)
    if revised_at is not None and identity.first_seen_at <= revised_at:
        mismatched = True
    elif identity.roster_binding:
        mismatched = identity.roster_binding != binding
    elif require_roster_proof and identity.user.is_walk_in:
        # Later hardware requests carry their own provenance, which cannot
        # establish which roster originally minted this legacy principal.
        mismatched = True
    else:
        recorded = HardwareRequest.objects.filter(
            makerspace_id=identity.makerspace_id, checkin_identity=identity,
        ).exclude(checkin_roster_binding="")
        mismatched = recorded.exclude(checkin_roster_binding=binding).exists()
    if mismatched:
        raise denied(
            "checkin_access_restricted",
            "This check-in identity belongs to a different roster. Contact makerspace staff.",
        )


def require_principal_account(user, signed_in_user_id):
    if not user.is_walk_in and user.pk != signed_in_user_id:
        raise denied("checkin_account_required", "Sign in to your account to continue.")


def _refresh_display_name(identity, entry):
    """Keep the principal recognisable when someone is renamed upstream.

    Only a walk-in's name can be refreshed, and only on a substantive change.
    """
    name = (entry.name or "").strip()[:200]
    if identity.user.is_walk_in and name and identity.user.display_name != name:
        identity.user.display_name = name
        identity.user.save(update_fields=["display_name"])
        audit.record(
            identity.user, "checkin.principal_name_updated",
            makerspace=identity.makerspace, target=identity,
            meta={"display_name_changed": True},
        )


def _touch_last_seen(identity):
    from apps.checkin.models import CheckinIdentity

    last_seen_at = timezone.now()
    # Do not use identity.save(): CheckinIdentity inherits ScopedPiiModelMixin, so
    # save() enters the mapped-write path and its write fence. A roster verification
    # during a rollback fence must not fail over this non-PII timestamp update.
    CheckinIdentity.objects.filter(pk=identity.pk).update(last_seen_at=last_seen_at)
    identity.last_seen_at = last_seen_at

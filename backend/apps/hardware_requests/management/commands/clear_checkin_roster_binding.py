from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, transaction
from django.utils import timezone
from psycopg2.errors import LockNotAvailable

from apps.accounts.models import User
from apps.audit import services as audit
from apps.backup.not_restored import TenantNotRestored
from apps.hardware_requests.models import HardwareRequest
from apps.makerspaces.models import Makerspace
from apps.tenant_migration.gate_errors import SourceMigrationGateError
from apps.tenant_migration.gate_runtime import assert_write_allowed


BATCH_SIZE = 500
MAX_ATTEMPTS = 5


@transaction.atomic
def _clear_once(makerspace, actor_id):
    assert_write_allowed(makerspace.pk)
    actor = User.objects.get(pk=actor_id) if actor_id is not None else None
    pending = HardwareRequest.objects.filter(makerspace=makerspace).exclude(checkin_roster_binding="")
    updated = 0
    after = 0
    while ids := list(
        pending.filter(pk__gt=after).order_by("pk").select_for_update(no_key=True)
        .values_list("pk", flat=True)[:BATCH_SIZE]
    ):
        updated += pending.filter(pk__in=ids).update(checkin_roster_binding="")
        after = ids[-1]

    # Reviewed handover takes request locks first. Public returns and triage can
    # already hold the space while waiting for a request, so do not wait here.
    makerspace = Makerspace.objects.select_for_update(no_key=True, nowait=True).get(pk=makerspace.pk)
    if pending.exists():
        # A binding committed while scanning. Release all locks before retrying
        # so the next request lock is always taken before the space lock.
        transaction.set_rollback(True)
        return None
    if updated:
        audit.record(
            actor,
            "checkin.roster_bindings_cleared",
            makerspace=makerspace,
            target=makerspace,
            meta={
                "row_count": updated,
                "cleared_at": timezone.now().isoformat(),
                "operator": "deployment_command",
            },
        )
    return updated


def _clear_bindings(makerspace, actor_id):
    for attempt in range(MAX_ATTEMPTS):
        try:
            if (updated := _clear_once(makerspace, actor_id)) is not None:
                return updated
        except OperationalError as exc:
            if not isinstance(exc.__cause__, LockNotAvailable):
                raise
            if attempt == MAX_ATTEMPTS - 1:
                break
            # The failed transaction has released the requests. Wait for the
            # active space holder without retaining any conflicting row locks.
            with transaction.atomic():
                Makerspace.objects.select_for_update(no_key=True).only("pk").get(pk=makerspace.pk)
    raise CommandError("Could not clear check-in roster bindings while the makerspace was busy. Retry the command.")


class Command(BaseCommand):
    help = "Clear saved check-in roster bindings after an unrecorded roster change."

    def add_arguments(self, parser):
        parser.add_argument("--makerspace", required=True, metavar="SLUG")
        parser.add_argument("--actor-id", type=int, help="Account to attribute the clear to in the audit log.")

    def handle(self, *args, **options):
        slug = options["makerspace"]
        try:
            makerspace = Makerspace.objects.get(slug=slug)
            updated = _clear_bindings(makerspace, options["actor_id"])
        except Makerspace.DoesNotExist as exc:
            raise CommandError(f"Makerspace {slug!r} not found.") from exc
        except User.DoesNotExist as exc:
            raise CommandError("Audit actor not found.") from exc
        except (SourceMigrationGateError, TenantNotRestored) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(f"Cleared {updated} check-in roster bindings for {slug}.")

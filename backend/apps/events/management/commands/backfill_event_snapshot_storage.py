"""Owner-operated, storage-only migration for immutable event snapshots."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.accounts.models import User
from apps.audit import services as audit
from apps.encryption.crypto import decrypt, encrypt
from apps.encryption.registry import fields_for
from apps.encryption.services import get_or_create_active_dek
from apps.encryption.write_fence import assert_mapped_write_allowed
from apps.events.models import EventAttendanceCertificate, EventFeedbackResponse
from apps.makerspaces.models import Makerspace
from apps.tenant_migration.gate_runtime import boundary_tenant_write


SNAPSHOTS = {
    EventFeedbackResponse: "events_feedback_response_immutable",
    EventAttendanceCertificate: "events_certificate_guard",
}


class Command(BaseCommand):
    help = "Encrypt legacy event snapshots in place using a PostgreSQL table-owner connection."

    def add_arguments(self, parser):
        parser.add_argument("--makerspace", required=True, type=int)
        parser.add_argument("--actor-id", required=True, type=int)
        parser.add_argument("--batch-size", default=100, type=int)

    def handle(self, *args, **options):
        if not settings.PII_ENCRYPTION_ENABLED:
            raise CommandError("Enable PII encryption before migrating event snapshots.")
        size = options["batch_size"]
        if size < 1:
            raise CommandError("--batch-size must be positive.")
        maker = Makerspace.objects.filter(pk=options["makerspace"]).first()
        actor = User.objects.filter(
            pk=options["actor_id"], is_superuser=True, is_active=True,
            access_status=User.AccessStatus.ACTIVE,
        ).first()
        if maker is None or actor is None:
            raise CommandError("Provide an existing makerspace and an active superuser.")

        for model, trigger in SNAPSHOTS.items():
            (field,) = fields_for(model)
            scope = field.makerspace_path.replace(".", "__")
            rows = model.objects.filter(**{scope: maker.pk}).exclude(
                **{f"{field.field_name}__startswith": "pii:gcm:v1:"},
            ).exclude(**{field.field_name: ""}).order_by("pk")
            after_pk = count = 0
            while rows.filter(pk__gt=after_pk).exists():
                with boundary_tenant_write(maker.pk), transaction.atomic():
                    batch = _rewrite_batch(
                        rows.filter(pk__gt=after_pk), field.field_name, trigger, maker, size,
                    )
                    if not batch:
                        break
                    audit.record(
                        actor, "pii.event_snapshot_storage_migrated", makerspace=maker, target=maker,
                        meta={
                            "model": model._meta.label, "rows": len(batch),
                            "before": {"storage": "plaintext"}, "after": {"storage": "envelope"},
                        },
                    )
                after_pk = batch[-1]
                count += len(batch)
            self.stdout.write(f"{model._meta.label}: migrated {count} snapshot(s).")


def _rewrite_batch(rows, field_name, trigger, maker, size):
    assert_mapped_write_allowed(maker.pk)
    active = get_or_create_active_dek(maker.pk)
    model = rows.model
    db_table = model._meta.db_table
    quote = connection.ops.quote_name
    table, column, guard = map(quote, (db_table, field_name, trigger))
    with connection.cursor() as cursor:
        # Exclude concurrent writes and row lockers while this owner-only DDL is open.
        # Ordinary reads continue seeing their transaction's snapshot.
        cursor.execute(f"LOCK TABLE {table} IN EXCLUSIVE MODE")
        batch = list(rows.values_list("pk", field_name)[:size])
        if not batch:
            return []
        cursor.execute(
            "SELECT tgenabled::text FROM pg_trigger WHERE tgrelid = %s::regclass AND tgname = %s",
            [db_table, trigger],
        )
        if cursor.fetchone() != ("O",):
            raise CommandError("Expected immutable event snapshot trigger is unavailable.")
        cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER {guard}")
        for pk, plaintext in batch:
            context = {"makerspace_id": maker.pk, "table": db_table, "pk": pk, "field": field_name}
            original = plaintext.encode("utf-8")
            envelope = encrypt(original, active.dek, key_version=active.key.version, **context)
            if decrypt(envelope, active.dek, **context) != original:
                raise CommandError("Event snapshot did not round-trip exactly.")
            cursor.execute(
                f"UPDATE {table} SET {column} = %s WHERE id = %s AND {column} = %s",
                [envelope, pk, plaintext],
            )
            if cursor.rowcount != 1:
                raise CommandError("Event snapshot changed during storage migration.")
        # DDL and data share the transaction. Failure rolls back the rewrite and guard change.
        cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER {guard}")
    return [pk for pk, _ in batch]

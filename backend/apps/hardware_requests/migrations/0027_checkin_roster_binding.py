"""Bind legacy check-in requests whose recorded roster configuration still matches."""

from hashlib import sha256

from django.db import migrations, models, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce

BATCH_SIZE = 500


def backfill_roster_bindings(apps, schema_editor):
    db = schema_editor.connection.alias
    requests = apps.get_model("hardware_requests", "HardwareRequest").objects.using(db)
    makerspaces = apps.get_model("makerspaces", "Makerspace").objects.using(db)
    audit = apps.get_model("audit", "AuditLog").objects.using(db)
    imports = apps.get_model("tenant_migration", "TenantImportJob").objects.using(db)

    candidates = requests.filter(
        checkin_identity__isnull=False,
        checkin_verified_at__isnull=False,
        checkin_roster_binding="",
    )
    last_pk = candidates.order_by("pk").values_list("pk", flat=True).last()
    if last_pk is None:
        return
    candidates = candidates.filter(pk__lte=last_pk)
    # Historical deployment URL changes have no audit event. Operators can clear
    # affected bindings with clear_checkin_roster_binding if such a default was
    # previously backfilled. On a fresh backfill, require a tenant-owned URL.
    roster_changes = (
        Q(action="checkin.settings_updated") & (
            Q(meta__fields__contains=["checkin_api_url"])
            | Q(meta__fields__contains=["checkin_space_id"])
        )
    )
    same_binding = Q(
        before_binding__isnull=False, after_binding__isnull=False,
        before_binding=F("after_binding"),
    )
    # Portable imports log completion and activation. Database-dump restores log
    # target encryption readiness during reconstruction of the imported tenant.
    import_events = Q(
        action__in=(
            "tenant_migration.import_completed",
            "tenant_migration.target_activated",
            "tenant_migration.target_encryption_ready",
        )
    )

    spaces = makerspaces.filter(
        Exists(candidates.filter(makerspace_id=OuterRef("pk"))),
        checkin_space_id__isnull=False,
    ).exclude(checkin_api_url="").order_by("pk").values_list("pk", flat=True)
    for space_pk in spaces.iterator(chunk_size=BATCH_SIZE):
        pending = candidates.filter(makerspace_id=space_pk)
        ordered = pending.order_by("pk").values_list("pk", flat=True)
        roster = makerspaces.filter(pk=space_pk).values_list("checkin_api_url", "checkin_space_id")
        audits = (
            audit.alias(
                before_binding=KeyTextTransform.from_lookup("meta__before__roster_binding"),
                after_binding=KeyTextTransform.from_lookup("meta__after__roster_binding"),
            )
            .filter(
                (roster_changes & ~same_binding) | import_events
                | Q(action="checkin.roster_bindings_cleared"),
                makerspace_id=space_pk,
            )
            .order_by("-created_at")
            .values_list("created_at", flat=True)
        )
        # A job is linked to its target in the materialization transaction, before
        # completion can be audited. FINALIZING jobs use the materialization time.
        import_times = (
            imports.filter(target_makerspace_id=space_pk)
            .annotate(imported_at=Coalesce("terminal_at", "updated_at"))
            .order_by("-imported_at")
            .values_list("imported_at", flat=True)
        )
        after = 0
        while ids := list(ordered.filter(pk__gt=after)[:BATCH_SIZE]):
            after = ids[-1]
            with transaction.atomic(using=db):
                # Handover, including 1.0.0, locks the request before its
                # makerspace. Match that order and read the roster under its
                # settings lock before writing a binding.
                locked_ids = list(
                    pending.filter(pk__in=ids).order_by("pk").select_for_update(no_key=True)
                    .values_list("pk", flat=True)
                )
                if not locked_ids:
                    continue
                config = roster.select_for_update(no_key=True).first()
                if config is None:
                    break
                url, space_id = config
                url = url.strip()
                if not url or space_id is None:
                    break
                eligible = pending.filter(pk__in=locked_ids)
                for cutoff in (audits.first(), import_times.first()):
                    if cutoff is not None:
                        eligible = eligible.filter(checkin_verified_at__gt=cutoff)
                binding = sha256(f"checkin-roster:v1:{url}:{space_id}".encode("utf-8"))
                eligible.update(checkin_roster_binding=binding.hexdigest())


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("audit", "0001_initial"),
        ("hardware_requests", "0026_request_cancellation"),
        ("makerspaces", "0071_makerspace_checkin_api_settings"),
        ("tenant_migration", "0008_resumable_import_finalization"),
    ]

    operations = [
        # Schema must commit before the backfill and be safe to replay after an interruption.
        migrations.RunSQL(
            """ALTER TABLE hardware_requests_hardwarerequest
               ADD COLUMN IF NOT EXISTS checkin_roster_binding varchar(64) DEFAULT '' NOT NULL""",
            """ALTER TABLE hardware_requests_hardwarerequest
               DROP COLUMN IF EXISTS checkin_roster_binding""",
            state_operations=[
                migrations.AddField(
                    model_name="hardwarerequest",
                    name="checkin_roster_binding",
                    field=models.CharField(blank=True, default="", db_default="", max_length=64),
                ),
            ],
        ),
        migrations.RunPython(backfill_roster_bindings, migrations.RunPython.noop),
    ]

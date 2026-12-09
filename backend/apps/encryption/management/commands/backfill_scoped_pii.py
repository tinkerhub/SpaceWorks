"""Encrypt fixed scoped PII and synchronize H3 search artifacts atomically."""

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.audit import services as audit
from apps.encryption.crypto import PiiKeyUnavailable, PiiUnavailable, is_envelope
from apps.encryption.registry import fields_for_label, registered_labels
from apps.encryption.write_fence import assert_mapped_write_allowed
from apps.makerspaces.models import Makerspace


IMMUTABLE_SNAPSHOTS = frozenset({
    "events.EventFeedbackResponse", "events.EventAttendanceCertificate",
})


class Command(BaseCommand):
    help = "Backfill authenticated scoped PII and its generation-bound indexes."

    def add_arguments(self, parser):
        parser.add_argument("--makerspace", type=int, required=True)
        parser.add_argument("--model", choices=sorted(registered_labels()), required=True)
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--resume-after-pk", type=int, default=0)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--verify-only", action="store_true")
        parser.add_argument("--actor-id", type=int)

    def handle(self, *args, **options):
        if options["batch_size"] < 1:
            raise CommandError("--batch-size must be positive")
        mutate = not options["dry_run"] and not options["verify_only"]
        if mutate and not settings.PII_ENCRYPTION_ENABLED:
            raise CommandError("PII_ENCRYPTION_ENABLED must be enabled before backfill.")
        label, makerspace_id = options["model"], options["makerspace"]
        model = apps.get_model(label)
        fields = fields_for_label(label)
        paths = {field.makerspace_path for field in fields}
        if len(paths) != 1 or None in paths:
            raise CommandError("Mapped fields must have one registry-declared tenant path.")
        scoped = model.objects.filter(**{paths.pop().replace(".", "__"): makerspace_id})
        makerspace = Makerspace.objects.filter(pk=makerspace_id).first()
        if makerspace is None:
            raise CommandError("Makerspace not found.")
        actor = None
        if options.get("actor_id") is not None:
            actor = User.objects.filter(
                pk=options["actor_id"], is_active=True, is_superuser=True,
                access_status=User.AccessStatus.ACTIVE,
            ).first()
            if actor is None:
                raise CommandError("--actor-id must identify an active superuser.")
        counts = {key: 0 for key in ("plaintext", "encrypted", "empty", "corrupt", "missing_key")}
        checkpoint = options["resume_after_pk"]
        while True:
            ids = list(scoped.filter(pk__gt=checkpoint).order_by("pk").values_list("pk", flat=True)[:options["batch_size"]])
            if not ids:
                break
            with transaction.atomic():
                batch_start = checkpoint
                previous_counts = counts.copy()
                batch = scoped.filter(pk__in=ids).order_by("pk")
                if mutate:
                    assert_mapped_write_allowed(makerspace_id)
                    batch = batch.select_for_update(of=("self",))
                rows = list(batch)
                for row in rows:
                    valid = True
                    has_plaintext = False
                    for field in fields:
                        raw = row.__dict__.get(field.field_name, "")
                        if raw in ("", None):
                            counts["empty"] += 1
                            continue
                        if is_envelope(raw):
                            try:
                                # Attribute access authenticates and never falls back to plaintext.
                                getattr(row, field.field_name)
                            except PiiKeyUnavailable:
                                counts["missing_key"] += 1
                                valid = False
                            except PiiUnavailable:
                                counts["corrupt"] += 1
                                valid = False
                            else:
                                counts["encrypted"] += 1
                            continue
                        counts["plaintext"] += 1
                        has_plaintext = True
                    if mutate and label in IMMUTABLE_SNAPSHOTS:
                        if has_plaintext:
                            raise CommandError(
                                "Legacy event snapshots require the immutable-snapshot "
                                "storage migration before backfill."
                            )
                    elif mutate and valid:
                        # save() uses the row PK + registry resolver and only encrypts source fields.
                        row.save()
                # Advance even if every selected row moved or disappeared before reload.
                checkpoint = ids[-1]
                if mutate and rows:
                    audit.record(
                        actor, "pii.backfill_batch", makerspace=makerspace, target=makerspace,
                        meta={
                            "model": label, "resume_after_pk": batch_start,
                            "checkpoint": checkpoint, "rows": len(rows),
                            "counts": {
                                key: value - previous_counts[key] for key, value in counts.items()
                            },
                        },
                    )
            self.stdout.write(f"checkpoint={checkpoint} plaintext={counts['plaintext']} encrypted={counts['encrypted']} empty={counts['empty']}")
        self.stdout.write(" ".join(f"{key}={value}" for key, value in counts.items()))
        if counts["missing_key"] or counts["corrupt"] or (
            not settings.PII_ENCRYPTION_DUAL_READ and counts["plaintext"]
        ):
            raise CommandError("Scoped PII verification failed.")

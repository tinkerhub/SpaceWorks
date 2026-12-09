"""Block an upgrade before DDL if the outgoing release still owns captures."""

from django.core.management import CommandError
from django.db import router

from .tenant_dump_catalog import CATALOG_SCHEMA_SHA256


def drain_message():
    return (
        "Pause new tenant dump capture requests and finish capture and derivation "
        "with the release that started them before retrying the upgrade."
    )


def require_drained_captures(*, using, apps, plan, **kwargs):
    # Django provides the pre-migration app registry. On a fresh installation, or
    # a target before 0009, this model does not exist in that registry yet.
    if plan and all(backwards for _, backwards in plan):
        return
    try:
        capture = apps.get_model("tenant_migration", "TenantDumpCapture")
    except LookupError:
        return
    if not router.allow_migrate_model(using, capture):
        return

    # Also check on an empty plan: an image rollback leaves migration history in
    # place but the previous image can still have started captures in the meantime.
    pending = list(
        capture.objects.using(using)
        .filter(status__in=("requested", "capturing", "captured", "deriving"))
        .exclude(catalog_digest=CATALOG_SCHEMA_SHA256)
        .order_by("created_at", "pk")
        .values_list("pk", "status")[:10]
    )
    if pending:
        sample = ", ".join(f"{pk} ({status})" for pk, status in pending)
        raise CommandError(
            f"Upgrade blocked by tenant dump captures with a different source catalog "
            f"(up to 10 shown): {sample}. {drain_message()}"
        )

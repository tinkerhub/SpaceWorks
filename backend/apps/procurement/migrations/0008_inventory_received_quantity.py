from collections import defaultdict
from itertools import islice

from django.db import migrations, models, transaction

BATCH_SIZE = 500
MAX_PK = (1 << 63) - 1


def backfill_posted_quantity(apps, schema_editor):
    item_model = apps.get_model("procurement", "ToBuyItem")
    audit_model = apps.get_model("audit", "AuditLog")
    db = schema_editor.connection.alias
    events = (
        audit_model.objects.using(db)
        .filter(
            action="procurement.moved_to_inventory", target_type="procurement.tobuyitem",
            makerspace_id__isnull=False,
        )
        .order_by("pk")
        .values_list("makerspace_id", "target_id", "meta")
        .iterator(chunk_size=BATCH_SIZE)
    )
    while batch := list(islice(events, BATCH_SIZE)):
        by_space = defaultdict(dict)
        for makerspace_id, target_id, meta in batch:
            if not isinstance(meta, dict) or not target_id.isascii() or not target_id.isdecimal():
                continue
            quantity = meta.get("quantity")
            item_id = int(target_id)
            if type(quantity) is int and 0 < quantity <= 1_000_000 and 0 < item_id <= MAX_PK:
                # 1.0.0 posted once. Keep the first valid event in insertion order.
                by_space[makerspace_id].setdefault(item_id, quantity)

        with transaction.atomic(using=db):
            for makerspace_id, quantities in by_space.items():
                item_model.objects.using(db).filter(
                    pk__in=quantities, makerspace_id=makerspace_id,
                    moved_to_inventory_at__isnull=False, inventory_received_quantity=0,
                ).update(
                    inventory_received_quantity=models.Case(
                        *(models.When(pk=item_id, then=models.Value(quantity))
                          for item_id, quantity in quantities.items()),
                        output_field=models.PositiveIntegerField(),
                    ),
                )


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("audit", "0008_audit_rotation_abort_retries"),
        ("procurement", "0007_tobuyitem_machine_type"),
    ]
    operations = [
        # Commit the column first and allow the backfill to resume after a failure.
        migrations.RunSQL(
            """ALTER TABLE procurement_tobuyitem
               ADD COLUMN IF NOT EXISTS inventory_received_quantity integer DEFAULT 0 NOT NULL
               CHECK (inventory_received_quantity >= 0)""",
            """ALTER TABLE procurement_tobuyitem
               DROP COLUMN IF EXISTS inventory_received_quantity""",
            state_operations=[
                migrations.AddField(
                    model_name="tobuyitem",
                    name="inventory_received_quantity",
                    field=models.PositiveIntegerField(default=0, db_default=0, editable=False),
                ),
            ],
        ),
        migrations.RunPython(backfill_posted_quantity, migrations.RunPython.noop),
    ]

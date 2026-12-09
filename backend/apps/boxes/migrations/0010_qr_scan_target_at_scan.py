from django.db import migrations, models, transaction

BATCH_SIZE = 500


def backfill_scan_targets(apps, schema_editor):
    connection = schema_editor.connection
    db = connection.alias
    scans = apps.get_model("boxes", "QrScanEvent").objects.using(db)
    ordered = scans.order_by("pk").values_list("pk", flat=True)
    last_pk = ordered.last()
    if last_pk is None:
        return
    pending = ordered.filter(
        pk__lte=last_pk, target_type_at_scan__isnull=True, target_id_at_scan__isnull=True,
    )

    after = 0
    while ids := list(pending.filter(pk__gt=after)[:BATCH_SIZE]):
        # PostgreSQL rolls trigger changes back with the UPDATE on any failure.
        # The trigger is enabled again before other transactions can write.
        with transaction.atomic(using=db), connection.cursor() as cursor:
            cursor.execute("ALTER TABLE boxes_qrscanevent DISABLE TRIGGER boxes_qrscanevent_no_update")
            cursor.execute(
                """
                UPDATE boxes_qrscanevent AS scan
                   SET target_type_at_scan = qr.target_type,
                       target_id_at_scan = qr.target_id
                  FROM boxes_qrcode AS qr
                 WHERE scan.id = ANY(%s)
                   AND scan.target_type_at_scan IS NULL
                   AND scan.target_id_at_scan IS NULL
                   AND scan.qr_code_id = qr.id
                   AND scan.makerspace_id = qr.makerspace_id
                   AND NOT EXISTS (
                       SELECT 1 FROM boxes_qrscanevent AS reassignment
                        WHERE reassignment.qr_code_id = qr.id
                          AND reassignment.context = 'reassignment'
                   )
                """,
                (ids,),
            )
            cursor.execute("ALTER TABLE boxes_qrscanevent ENABLE TRIGGER boxes_qrscanevent_no_update")
        after = ids[-1]


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("boxes", "0009_qrscanevent_qrscan_ms_qrcode_created_idx_and_more"),
    ]

    operations = [
        # Commit the columns before the backfill, and allow a retry after a
        # committed batch without adding the columns again.
        migrations.RunSQL(
            """
            ALTER TABLE boxes_qrscanevent
                ADD COLUMN IF NOT EXISTS target_type_at_scan varchar(20),
                ADD COLUMN IF NOT EXISTS target_id_at_scan integer CHECK (target_id_at_scan >= 0)
            """,
            """
            ALTER TABLE boxes_qrscanevent
                DROP COLUMN IF EXISTS target_id_at_scan,
                DROP COLUMN IF EXISTS target_type_at_scan
            """,
            state_operations=[
                migrations.AddField(
                    model_name="qrscanevent",
                    name="target_type_at_scan",
                    field=models.CharField(
                        choices=[("box", "Box"), ("product", "Product"), ("asset", "Asset")],
                        max_length=20,
                        null=True,
                    ),
                ),
                migrations.AddField(
                    model_name="qrscanevent",
                    name="target_id_at_scan",
                    field=models.PositiveIntegerField(null=True),
                ),
            ],
        ),
        migrations.RunPython(backfill_scan_targets, migrations.RunPython.noop),
    ]

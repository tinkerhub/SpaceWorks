from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("payments", "0017_late_capture_refund")]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    [
                        'DROP INDEX CONCURRENTLY IF EXISTS "payment_late_capture_once"',
                        'CREATE UNIQUE INDEX CONCURRENTLY "payment_late_capture_once" '
                        'ON "payments_payment" ("makerspace_id", "provider", "late_capture_fingerprint") '
                        'WHERE "late_capture_fingerprint" IS NOT NULL',
                    ],
                    'DROP INDEX CONCURRENTLY IF EXISTS "payment_late_capture_once"',
                ),
            ],
            state_operations=[
                migrations.AddConstraint(
                    model_name="payment",
                    constraint=models.UniqueConstraint(
                        fields=["makerspace", "provider", "late_capture_fingerprint"],
                        condition=models.Q(late_capture_fingerprint__isnull=False),
                        name="payment_late_capture_once",
                    ),
                ),
            ],
        ),
    ]

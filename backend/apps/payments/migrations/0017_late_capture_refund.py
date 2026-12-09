from importlib import import_module

from django.db import migrations, models


PREVIOUS_GUARD = import_module(
    "apps.payments.migrations.0015_payment_refund_markers"
).FORWARD_SQL
LATE_MARKERS = """
    OR (OLD.late_capture_fingerprint IS NOT NULL AND NEW.late_capture_fingerprint IS DISTINCT FROM OLD.late_capture_fingerprint)
    OR (OLD.late_refund_due_at IS NOT NULL AND NEW.late_refund_due_at IS DISTINCT FROM OLD.late_refund_due_at)
    OR (OLD.late_refunded_at IS NOT NULL AND NEW.late_refunded_at IS DISTINCT FROM OLD.late_refunded_at)
"""
GUARD = PREVIOUS_GUARD.replace(
    "  ) THEN\n    RAISE EXCEPTION 'payment refund markers are write-once';",
    LATE_MARKERS + "  ) THEN\n    RAISE EXCEPTION 'payment refund markers are write-once';",
)


class Migration(migrations.Migration):
    dependencies = [("payments", "0016_membership_dues_per_activation")]
    operations = [
        migrations.AddField(
            model_name="payment", name="late_capture_fingerprint",
            field=models.CharField(max_length=64, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="payment", name="late_refund_due_at",
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="payment", name="late_refunded_at",
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.RunSQL(GUARD, PREVIOUS_GUARD),
    ]

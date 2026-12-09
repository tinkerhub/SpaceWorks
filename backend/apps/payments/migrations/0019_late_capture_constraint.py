from django.contrib.postgres.operations import AddConstraintNotValid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payments", "0018_late_capture_index")]
    operations = [
        AddConstraintNotValid(
            model_name="payment",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(late_capture_fingerprint__isnull=True, late_refund_due_at__isnull=True, late_refunded_at__isnull=True)
                    | models.Q(late_capture_fingerprint__isnull=False, late_refund_due_at__isnull=False, status__in=("canceled", "paid_offline"))
                ),
                name="payment_late_refund_requires_capture",
            ),
        ),
    ]

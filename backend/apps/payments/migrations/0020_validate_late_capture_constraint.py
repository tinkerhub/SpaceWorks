from django.contrib.postgres.operations import ValidateConstraint
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("payments", "0019_late_capture_constraint")]
    operations = [
        ValidateConstraint(model_name="payment", name="payment_late_refund_requires_capture"),
    ]

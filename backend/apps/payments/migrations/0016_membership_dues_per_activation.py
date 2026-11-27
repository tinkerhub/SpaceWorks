from django.db import migrations, models


# Membership dues become one charge per ACTIVATION PERIOD instead of one per membership
# row: a revoked member who is reactivated owes fresh dues, and the earlier period's
# (cancelled or paid) charge is kept as immutable history. Every other subject keeps
# exactly one charge. Schema-only: existing rows already satisfy both constraints (the
# old one allowed at most one row per subject), so no data is touched.
class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0015_payment_refund_markers"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="payment",
            name="payment_one_per_subject",
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("subject_type", "makerspace_membership"), _negated=True),
                fields=("makerspace", "subject_type", "subject_id"),
                name="payment_one_per_subject",
            ),
        ),
        migrations.AddConstraint(
            model_name="payment",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "pending"), ("subject_type", "makerspace_membership")),
                fields=("makerspace", "subject_type", "subject_id"),
                name="payment_one_open_membership_dues",
            ),
        ),
    ]

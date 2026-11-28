"""Email uniqueness applies to non-cancelled registrations only.

Re-registering after a cancellation now creates a new row (and so a fresh charge) instead
of reviving the cancelled row and its cancelled charge. Index-only: no row is read or
written, so on a deployment that never ran events this is a no-op in effect. The reverse
re-creates the full constraints and succeeds whenever no email has been re-registered
after a cancellation (always true on a deployment without events).
"""

from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("events", "0022_certificate_revocation_guard")]

    operations = [
        migrations.RemoveConstraint(
            model_name="eventregistration", name="uniq_event_registration_email",
        ),
        migrations.RemoveConstraint(
            model_name="eventregistration", name="uniq_event_registration_email_hash",
        ),
        migrations.AddConstraint(
            model_name="eventregistration",
            constraint=models.UniqueConstraint(
                condition=~Q(status="cancelled"),
                fields=("event", "email"),
                name="uniq_event_registration_email_live",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventregistration",
            constraint=models.UniqueConstraint(
                condition=Q(email_hash_generation__isnull=False, email_exact_hash__isnull=False)
                & ~Q(status="cancelled"),
                fields=("event", "email_hash_generation", "email_exact_hash"),
                name="uniq_event_registration_email_hash_live",
            ),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("machines", "0028_service_request_review_retry_cancellation")]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    # A cancelled concurrent build can leave an invalid index. The
                    # first statement clears it so a retry builds the index again.
                    [
                        'DROP INDEX CONCURRENTLY IF EXISTS "service_req_retry_digest_once"',
                        'CREATE UNIQUE INDEX CONCURRENTLY "service_req_retry_digest_once" '
                        'ON "machines_machineservicerequest" ("idempotency_scope_digest") '
                        'WHERE "idempotency_scope_digest" IS NOT NULL',
                    ],
                    'DROP INDEX CONCURRENTLY IF EXISTS "service_req_retry_digest_once"',
                ),
            ],
            state_operations=[
                migrations.AddConstraint(
                    model_name="machineservicerequest",
                    constraint=models.UniqueConstraint(
                        fields=["idempotency_scope_digest"],
                        condition=models.Q(idempotency_scope_digest__isnull=False),
                        name="service_req_retry_digest_once",
                    ),
                ),
            ],
        ),
    ]

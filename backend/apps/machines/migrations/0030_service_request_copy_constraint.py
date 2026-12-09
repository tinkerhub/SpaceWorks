from django.contrib.postgres.operations import AddConstraintNotValid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("machines", "0029_service_request_retry_index")]
    operations = [
        AddConstraintNotValid(
            model_name="machineservicerequest",
            constraint=models.CheckConstraint(
                condition=models.Q(accepted_copies__gte=0),
                name="service_req_accepted_copies_nonnegative",
            ),
        ),
    ]

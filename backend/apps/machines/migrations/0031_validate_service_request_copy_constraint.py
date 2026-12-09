from django.contrib.postgres.operations import ValidateConstraint
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("machines", "0030_service_request_copy_constraint")]
    operations = [
        ValidateConstraint(
            model_name="machineservicerequest", name="service_req_accepted_copies_nonnegative",
        ),
    ]

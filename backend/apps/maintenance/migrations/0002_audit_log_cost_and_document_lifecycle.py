from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("maintenance", "0001_initial")]
    operations = [
        migrations.AddField(
            model_name="maintenancelog", name="cost_currency",
            field=models.CharField(max_length=3, blank=True, default="", db_default="", editable=False),
        ),
        migrations.AddField(
            model_name="maintenancelogdocument", name="delete_requested",
            field=models.BooleanField(default=False, editable=False, db_default=False),
        ),
    ]

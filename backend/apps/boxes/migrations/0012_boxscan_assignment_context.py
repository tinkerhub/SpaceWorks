from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("boxes", "0011_scan_capture_source")]

    operations = [
        migrations.AlterField(
            model_name="boxscan",
            name="context",
            field=models.CharField(
                max_length=20,
                choices=[("issue", "Issue"), ("return", "Return"), ("assignment", "Assignment")],
            ),
        ),
    ]

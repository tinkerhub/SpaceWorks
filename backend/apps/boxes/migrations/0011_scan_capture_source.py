from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("boxes", "0010_qr_scan_target_at_scan")]

    operations = [
        migrations.AddField(
            model_name=model,
            name="capture_source",
            field=models.CharField(
                max_length=11, default="unspecified", db_default="unspecified",
                choices=[
                    ("unspecified", "Unspecified"), ("camera", "Camera"),
                    ("manual", "Manual entry"), ("list", "List selection"),
                ],
            ),
        )
        for model in ("boxscan", "qrscanevent")
    ]

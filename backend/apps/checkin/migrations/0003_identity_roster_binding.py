from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("checkin", "0002_checkinidentity_uniq_checkin_identity_mid_plain")]

    operations = [
        migrations.AddField(
            model_name="checkinidentity",
            name="roster_binding",
            field=models.CharField(blank=True, default="", db_default="", max_length=64),
        ),
    ]

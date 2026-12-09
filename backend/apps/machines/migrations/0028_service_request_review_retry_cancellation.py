from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('machines', '0027_restore_cnc_router_name'),
    ]

    operations = [
        migrations.AddField(
            model_name='machineservicerequest',
            name='accepted_copies',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='machineservicerequest',
            name='cancelled_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='machineservicerequest',
            name='idempotency_input_digest',
            field=models.CharField(blank=True, default='', db_default='', editable=False, max_length=64),
        ),
        migrations.AddField(
            model_name='machineservicerequest',
            name='idempotency_scope_digest',
            field=models.CharField(editable=False, max_length=64, null=True),
        ),
        migrations.AlterField(
            model_name='machineservicerequest',
            name='status',
            field=models.CharField(choices=[('pending', 'Pending'), ('accepted', 'Accepted'), ('in_progress', 'In progress'), ('completed', 'Completed'), ('collected', 'Collected'), ('rejected', 'Rejected'), ('failed', 'Failed'), ('cancelled', 'Cancelled')], db_index=True, default='pending', max_length=32),
        ),
        migrations.AlterField(
            model_name='servicerequestconsumption',
            name='outcome',
            field=models.CharField(choices=[('completed', 'Completed'), ('failed', 'Failed'), ('cancelled', 'Cancelled')], max_length=16),
        ),
    ]

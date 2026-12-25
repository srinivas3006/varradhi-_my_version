from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('notifications', '0010_alter_notification_event_type'),
    ]

    operations = [
        migrations.AlterField(
            model_name='notification',
            name='status',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'),
                    ('processing', 'Processing'),
                    ('sent', 'Sent'),
                    ('failed', 'Failed'),
                    ('partial', 'Partially Sent'),
                    ('cancelled', 'Cancelled'),
                    ('no_recipients', 'No Eligible Recipients'),
                ],
                db_index=True,
                default='pending',
                max_length=20,
            ),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('notifications', '0009_notification_event_type'),
    ]

    operations = [
        migrations.AlterField(
            model_name='notification',
            name='event_type',
            field=models.CharField(
                blank=True,
                db_default='',
                default='',
                db_index=True,
                help_text='Client navigation event, for example ugc_approved or citizen_news.',
                max_length=40,
            ),
        ),
    ]

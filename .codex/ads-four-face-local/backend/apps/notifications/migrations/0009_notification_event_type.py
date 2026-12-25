from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('notifications', '0008_notification_recipient_cursor'),
    ]

    operations = [
        migrations.AddField(
            model_name='notification',
            name='event_type',
            field=models.CharField(
                blank=True,
                db_index=True,
                help_text='Client navigation event, for example ugc_approved or citizen_news.',
                max_length=40,
            ),
        ),
    ]

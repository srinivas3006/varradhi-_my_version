from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('notifications', '0011_alter_notification_status')]

    operations = [
        migrations.AlterField(
            model_name='notificationpreference', name='max_per_hour',
            field=models.PositiveSmallIntegerField(blank=True, default=None, null=True),
        ),
        migrations.AlterField(
            model_name='notificationpreference', name='max_per_day',
            field=models.PositiveSmallIntegerField(blank=True, default=None, null=True),
        ),
    ]

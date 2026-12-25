from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0005_adbanner_daily_cap_and_formats'),
    ]

    operations = [
        migrations.AddField(
            model_name='adbanner',
            name='display_duration_seconds',
            field=models.PositiveSmallIntegerField(
                default=0,
                help_text='How long the frontend should display timed ad formats. 0 lets the frontend use its default duration.',
            ),
        ),
    ]

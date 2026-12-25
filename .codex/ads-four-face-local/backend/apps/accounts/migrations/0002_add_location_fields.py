# Generated manually: add lightweight user location fields
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='location_lat',
            field=models.FloatField(blank=True, help_text='Last known latitude from client (approx).', null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='location_lon',
            field=models.FloatField(blank=True, help_text='Last known longitude from client (approx).', null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='location_city',
            field=models.CharField(blank=True, db_index=True, help_text='Last known city from client.', max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='location_state',
            field=models.CharField(blank=True, db_index=True, help_text='Last known state from client.', max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='location_country',
            field=models.CharField(blank=True, db_index=True, help_text='Last known country from client.', max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='location_updated_at',
            field=models.DateTimeField(blank=True, help_text='When location was last updated by client.', null=True),
        ),
    ]

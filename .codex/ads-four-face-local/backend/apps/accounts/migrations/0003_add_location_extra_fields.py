from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0002_add_location_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='location_district',
            field=models.CharField(max_length=100, blank=True, null=True, db_index=True, help_text='Last known district (derived from reverse geocode).'),
        ),
        migrations.AddField(
            model_name='user',
            name='location_village',
            field=models.CharField(max_length=150, blank=True, null=True, db_index=True, help_text='Last known village/locality (derived from reverse geocode).'),
        ),
        migrations.AddField(
            model_name='user',
            name='location_source',
            field=models.CharField(max_length=50, blank=True, null=True, db_index=True, help_text='Source of the location (client, nominatim, etc).'),
        ),
    ]

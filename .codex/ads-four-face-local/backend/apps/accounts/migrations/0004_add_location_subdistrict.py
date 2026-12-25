from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_add_location_extra_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='location_subdistrict',
            field=models.CharField(max_length=150, blank=True, null=True, db_index=True, help_text='Last known subdistrict/mandal (derived from reverse geocode).'),
        ),
    ]

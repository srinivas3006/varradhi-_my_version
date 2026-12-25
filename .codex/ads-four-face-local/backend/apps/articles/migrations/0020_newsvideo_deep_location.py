from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0019_alter_article_status_articleworkflowlog'),
    ]

    operations = [
        migrations.AddField(
            model_name='newsvideo',
            name='city',
            field=models.CharField(blank=True, db_index=True, max_length=150),
        ),
        migrations.AddField(
            model_name='newsvideo',
            name='district',
            field=models.CharField(blank=True, db_index=True, max_length=150),
        ),
        migrations.AddField(
            model_name='newsvideo',
            name='location_tags',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='newsvideo',
            name='subdistrict',
            field=models.CharField(blank=True, db_index=True, max_length=150),
        ),
        migrations.AddField(
            model_name='newsvideo',
            name='village',
            field=models.CharField(blank=True, db_index=True, max_length=150),
        ),
        migrations.AddIndex(
            model_name='newsvideo',
            index=models.Index(fields=['state', 'district'], name='newsvideo_state_district_idx'),
        ),
    ]

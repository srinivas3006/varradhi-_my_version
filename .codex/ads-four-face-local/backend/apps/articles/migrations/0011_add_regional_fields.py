from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0010_alter_livenews_youtube_video_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='article',
            name='state',
            field=models.CharField(blank=True, db_index=True, max_length=50, null=True),
        ),
        migrations.AddField(
            model_name='article',
            name='district',
            field=models.CharField(blank=True, db_index=True, max_length=100, null=True),
        ),
        migrations.AddField(
            model_name='article',
            name='is_regional',
            field=models.BooleanField(default=False, db_index=True),
        ),
        migrations.AddField(
            model_name='article',
            name='is_andhra',
            field=models.BooleanField(default=False, db_index=True),
        ),
        migrations.AddField(
            model_name='article',
            name='is_telangana',
            field=models.BooleanField(default=False, db_index=True),
        ),
        migrations.AddField(
            model_name='article',
            name='priority_score',
            field=models.FloatField(default=0.0, db_index=True),
        ),
        migrations.AddField(
            model_name='article',
            name='location_tags',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddIndex(
            model_name='article',
            index=models.Index(fields=['state'], name='article_state_idx'),
        ),
        migrations.AddIndex(
            model_name='article',
            index=models.Index(fields=['district'], name='article_district_idx'),
        ),
        migrations.AddIndex(
            model_name='article',
            index=models.Index(fields=['priority_score'], name='article_priority_score_idx'),
        ),
    ]

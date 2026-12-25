import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('ugc', '0009_usernewssubmission_canonical_locations'),
    ]

    operations = [
        migrations.CreateModel(
            name='UserNewsSubmissionMedia',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('media_type', models.CharField(choices=[('IMAGE', 'Image'), ('VIDEO', 'Video'), ('SHORT_VIDEO', 'Short Video')], db_index=True, max_length=20)),
                ('media_url', models.URLField(max_length=1000)),
                ('thumbnail_url', models.URLField(blank=True, max_length=1000)),
                ('original_media_url', models.URLField(blank=True, max_length=1000)),
                ('branded_media_url', models.URLField(blank=True, max_length=1000)),
                ('media_metadata', models.JSONField(blank=True, default=dict)),
                ('upload_status', models.CharField(choices=[('PENDING', 'Pending'), ('PROCESSING', 'Processing'), ('READY', 'Ready'), ('FAILED', 'Failed')], db_index=True, default='READY', max_length=20)),
                ('validation_status', models.CharField(choices=[('VALID', 'Valid'), ('INVALID', 'Invalid'), ('REVIEW_REQUIRED', 'Review Required')], db_index=True, default='VALID', max_length=20)),
                ('sort_order', models.PositiveSmallIntegerField(db_index=True, default=0)),
                ('is_primary', models.BooleanField(db_index=True, default=False)),
                ('submission', models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.CASCADE, related_name='media_items', to='ugc.usernewssubmission')),
            ],
            options={
                'db_table': 'ugc_submission_media',
                'ordering': ['sort_order', 'created_at', 'id'],
            },
        ),
        migrations.AddIndex(
            model_name='usernewssubmissionmedia',
            index=models.Index(fields=['submission', 'sort_order'], name='ugc_submiss_submiss_e3f595_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmissionmedia',
            index=models.Index(fields=['submission', 'is_primary'], name='ugc_submiss_submiss_973703_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmissionmedia',
            index=models.Index(fields=['media_type'], name='ugc_submiss_media_t_d075cd_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmissionmedia',
            index=models.Index(fields=['upload_status'], name='ugc_submiss_upload__6dc3b9_idx'),
        ),
    ]

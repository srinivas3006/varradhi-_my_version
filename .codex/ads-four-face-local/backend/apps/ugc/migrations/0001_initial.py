# Generated for UGC foundation.

import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='UserOTP',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('mobile', models.CharField(db_index=True, max_length=20)),
                ('otp_code', models.CharField(max_length=6)),
                ('purpose', models.CharField(choices=[('ugc_submission', 'UGC Submission')], default='ugc_submission', max_length=50)),
                ('verified', models.BooleanField(default=False)),
                ('attempts', models.PositiveSmallIntegerField(default=0)),
                ('expires_at', models.DateTimeField(db_index=True)),
            ],
            options={
                'db_table': 'ugc_user_otps',
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='UserNewsSubmission',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('mobile', models.CharField(db_index=True, max_length=20)),
                ('title', models.CharField(max_length=255)),
                ('description', models.TextField()),
                ('category', models.CharField(blank=True, max_length=100)),
                ('content_type', models.CharField(choices=[('TEXT', 'Text'), ('IMAGE', 'Image'), ('VIDEO', 'Video')], max_length=10)),
                ('media_url', models.URLField(blank=True, max_length=1000)),
                ('thumbnail_url', models.URLField(blank=True, max_length=1000)),
                ('location_lat', models.DecimalField(decimal_places=6, max_digits=9)),
                ('location_lon', models.DecimalField(decimal_places=6, max_digits=9)),
                ('village', models.CharField(blank=True, max_length=150)),
                ('subdistrict', models.CharField(blank=True, max_length=150)),
                ('district', models.CharField(blank=True, db_index=True, max_length=150)),
                ('state', models.CharField(blank=True, db_index=True, max_length=150)),
                ('country', models.CharField(blank=True, max_length=150)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')], db_index=True, default='PENDING', max_length=20)),
                ('source_type', models.CharField(choices=[('USER_UPLOAD', 'User Upload')], default='USER_UPLOAD', max_length=30)),
                ('admin_notes', models.TextField(blank=True)),
                ('mobile_verified', models.BooleanField(default=False)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='ugc_submissions', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'ugc_user_news_submissions',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='userotp',
            index=models.Index(fields=['mobile'], name='ugc_user_ot_mobile_c419d2_idx'),
        ),
        migrations.AddIndex(
            model_name='userotp',
            index=models.Index(fields=['expires_at'], name='ugc_user_ot_expires_074873_idx'),
        ),
        migrations.AddIndex(
            model_name='userotp',
            index=models.Index(fields=['mobile', 'purpose', 'verified'], name='ugc_user_ot_mobile_e12ad2_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['status'], name='ugc_user_ne_status_9dec30_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['created_at'], name='ugc_user_ne_created_9be8dc_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['district'], name='ugc_user_ne_distric_3bd979_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['state'], name='ugc_user_ne_state_7b38ca_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['mobile'], name='ugc_user_ne_mobile_a10230_idx'),
        ),
    ]

import uuid

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0025_articlecomment_article_comment_count_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='ArticleMedia',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('media_type', models.CharField(choices=[('image', 'Image'), ('video', 'Video')], db_index=True, max_length=10)),
                ('file', models.FileField(blank=True, upload_to='articles/media/%Y/%m/')),
                ('url', models.TextField(blank=True)),
                ('thumbnail_url', models.TextField(blank=True)),
                ('caption', models.CharField(blank=True, max_length=255)),
                ('sort_order', models.PositiveSmallIntegerField(db_index=True, default=0)),
                ('is_primary', models.BooleanField(db_index=True, default=False)),
                ('article', models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.CASCADE, related_name='media_items', to='articles.article')),
            ],
            options={
                'db_table': 'article_media',
                'ordering': ['sort_order', 'created_at', 'id'],
            },
        ),
        migrations.AddIndex(
            model_name='articlemedia',
            index=models.Index(fields=['article', 'sort_order'], name='article_med_article_90d710_idx'),
        ),
        migrations.AddIndex(
            model_name='articlemedia',
            index=models.Index(fields=['article', 'is_primary'], name='article_med_article_541828_idx'),
        ),
        migrations.AddIndex(
            model_name='articlemedia',
            index=models.Index(fields=['media_type'], name='article_med_media_t_fbfd07_idx'),
        ),
    ]

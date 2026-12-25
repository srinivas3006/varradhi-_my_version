from django.db import migrations, models


def infer_article_coverage(apps, schema_editor):
    Article = apps.get_model('articles', 'Article')

    for article in Article.objects.all().only(
        'id',
        'state',
        'district',
        'canonical_state',
        'canonical_district',
        'canonical_subdistrict',
        'canonical_village',
        'metadata',
        'coverage_level',
    ).iterator(chunk_size=1000):
        metadata = article.metadata or {}
        if article.canonical_village_id or article.canonical_subdistrict_id or metadata.get('village') or metadata.get('subdistrict') or metadata.get('city'):
            coverage_level = 'local'
        elif article.canonical_district_id or article.district:
            coverage_level = 'district'
        elif article.canonical_state_id or article.state:
            coverage_level = 'state'
        else:
            coverage_level = 'global'
        Article.objects.filter(pk=article.pk).update(coverage_level=coverage_level)


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0026_articlemedia'),
    ]

    operations = [
        migrations.AddField(
            model_name='article',
            name='coverage_level',
            field=models.CharField(
                choices=[
                    ('local', 'Local'),
                    ('district', 'District'),
                    ('state', 'State'),
                    ('global', 'Global'),
                ],
                db_index=True,
                default='global',
                help_text='Audience reach for location-aware article visibility: local, district, state, or global.',
                max_length=20,
            ),
        ),
        migrations.RunPython(infer_article_coverage, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name='article',
            index=models.Index(fields=['coverage_level', 'status', 'published_at'], name='article_coverage_feed_idx'),
        ),
    ]

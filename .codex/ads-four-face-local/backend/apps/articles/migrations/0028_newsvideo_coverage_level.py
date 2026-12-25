from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0027_article_coverage_level'),
    ]

    operations = [
        migrations.AddField(
            model_name='newsvideo',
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
                help_text='Audience reach for location-aware video visibility: local, district, state, or global.',
                max_length=20,
            ),
        ),
        migrations.AddIndex(
            model_name='newsvideo',
            index=models.Index(fields=['coverage_level', 'published_at'], name='newsvideo_coverage_idx'),
        ),
    ]

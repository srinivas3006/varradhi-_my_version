from django.db import migrations
from django.utils import timezone


def baseline_existing_articles(apps, schema_editor):
    """Restoring pre-upgrade published articles must not produce a fresh alert."""
    Article = apps.get_model('articles', 'Article')
    Notification = apps.get_model('notifications', 'Notification')
    alias = schema_editor.connection.alias
    rows = []
    articles = Article.objects.using(alias).filter(
        status__in=['published', 'archived'], published_at__lte=timezone.now(),
    ).values_list('pk', 'slug').iterator(chunk_size=500)
    for pk, slug in articles:
        rows.append(Notification(
            event_key=f'publication:article:{pk}', content_type='article',
            content_id=pk, content_slug=slug, status='cancelled',
            title='Existing publication baseline', body='Pre-upgrade publication; no notification sent.',
            target_type='all', recipients_built=True,
        ))
        if len(rows) == 500:
            Notification.objects.using(alias).bulk_create(rows, ignore_conflicts=True, batch_size=500)
            rows = []
    if rows:
        Notification.objects.using(alias).bulk_create(rows, ignore_conflicts=True, batch_size=500)


class Migration(migrations.Migration):
    atomic = False
    dependencies = [
        ('notifications', '0006_guestdevicesession_owner_and_more'),
        ('articles', '0026_articlemedia'),
    ]
    operations = [migrations.RunPython(baseline_existing_articles, migrations.RunPython.noop)]

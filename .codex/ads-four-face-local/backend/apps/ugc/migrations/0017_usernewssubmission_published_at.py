from django.db import migrations, models
from django.db.models import F


def backfill_published_at(apps, schema_editor):
    submission = apps.get_model('ugc', 'UserNewsSubmission')
    submission.objects.filter(
        status__in=['APPROVED', 'UNPUBLISHED'],
        published_at__isnull=True,
    ).update(published_at=F('updated_at'))


class Migration(migrations.Migration):
    dependencies = [
        ('ugc', '0016_alter_moderationlog_action'),
    ]

    operations = [
        migrations.AddField(
            model_name='usernewssubmission',
            name='published_at',
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
        migrations.RunPython(backfill_published_at, migrations.RunPython.noop),
    ]

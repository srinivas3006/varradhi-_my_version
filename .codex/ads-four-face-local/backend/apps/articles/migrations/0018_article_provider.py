from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0017_article_thumbnail_source'),
    ]

    operations = [
        migrations.AddField(
            model_name='article',
            name='provider',
            field=models.CharField(max_length=100, blank=True, help_text='Compact provider key for upstream source, e.g., tv9telugu, sakshi'),
        ),
    ]

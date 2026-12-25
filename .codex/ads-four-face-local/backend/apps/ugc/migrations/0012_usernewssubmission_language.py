from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ugc', '0011_usernewssubmission_dislike_count_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='usernewssubmission',
            name='language',
            field=models.CharField(db_index=True, default='te', max_length=10),
        ),
    ]

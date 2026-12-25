from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('articles', '0029_articlereport_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='livenews',
            name='language',
            field=models.CharField(db_index=True, default='te', max_length=10),
        ),
    ]

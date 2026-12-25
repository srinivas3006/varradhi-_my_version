# Generated for VARADHI Phase 2A canonical article locations.

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('locations', '0002_district_lgd_district_code_state_lgd_state_code_and_more'),
        ('articles', '0021_newsvideo_thumbnail_file_newsvideo_video_file_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='article',
            name='canonical_state',
            field=models.ForeignKey(
                blank=True,
                help_text='Canonical state reference. Legacy state text remains the API/feed contract.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='articles',
                to='locations.state',
            ),
        ),
        migrations.AddField(
            model_name='article',
            name='canonical_district',
            field=models.ForeignKey(
                blank=True,
                help_text='Canonical district reference. Derived legacy fields remain synchronized on write.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='articles',
                to='locations.district',
            ),
        ),
        migrations.AddField(
            model_name='article',
            name='canonical_subdistrict',
            field=models.ForeignKey(
                blank=True,
                help_text='Canonical subdistrict/mandal reference.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='articles',
                to='locations.subdistrict',
            ),
        ),
        migrations.AddField(
            model_name='article',
            name='canonical_village',
            field=models.ForeignKey(
                blank=True,
                help_text='Most specific canonical village/locality reference when available.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='articles',
                to='locations.village',
            ),
        ),
    ]
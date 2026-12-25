# Generated for VARADHI canonical UGC location integration.

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('locations', '0002_district_lgd_district_code_state_lgd_state_code_and_more'),
        ('ugc', '0008_usernewssubmission_branded_at_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='usernewssubmission',
            name='canonical_state',
            field=models.ForeignKey(
                blank=True,
                help_text='Canonical state reference. Legacy text fields remain the API/feed contract.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='ugc_submissions',
                to='locations.state',
            ),
        ),
        migrations.AddField(
            model_name='usernewssubmission',
            name='canonical_district',
            field=models.ForeignKey(
                blank=True,
                help_text='Canonical district reference for hyperlocal matching.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='ugc_submissions',
                to='locations.district',
            ),
        ),
        migrations.AddField(
            model_name='usernewssubmission',
            name='canonical_subdistrict',
            field=models.ForeignKey(
                blank=True,
                help_text='Canonical subdistrict/mandal reference for hyperlocal matching.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='ugc_submissions',
                to='locations.subdistrict',
            ),
        ),
        migrations.AddField(
            model_name='usernewssubmission',
            name='canonical_village',
            field=models.ForeignKey(
                blank=True,
                help_text='Most specific canonical village/locality reference when available.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='ugc_submissions',
                to='locations.village',
            ),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['canonical_state'], name='ugc_user_ne_canonic_d90e2d_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['canonical_district'], name='ugc_user_ne_canonic_2773a1_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['canonical_subdistrict'], name='ugc_user_ne_canonic_4c39f0_idx'),
        ),
        migrations.AddIndex(
            model_name='usernewssubmission',
            index=models.Index(fields=['canonical_village'], name='ugc_user_ne_canonic_86fc5d_idx'),
        ),
    ]


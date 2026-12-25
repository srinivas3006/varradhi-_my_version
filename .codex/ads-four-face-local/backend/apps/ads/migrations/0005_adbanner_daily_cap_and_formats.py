from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ads', '0004_adbanner_media_uploads'),
    ]

    operations = [
        migrations.AddField(
            model_name='adbanner',
            name='daily_max_impressions_per_user',
            field=models.PositiveSmallIntegerField(
                default=0,
                help_text='Maximum impression/viewability events per user/device per local day. 0 uses the global default cap.',
            ),
        ),
        migrations.AlterField(
            model_name='adbanner',
            name='ad_type',
            field=models.CharField(
                choices=[
                    ('banner', 'Banner Image'),
                    ('box', 'Box-Type Ad'),
                    ('three_d', '3D Ad'),
                    ('interstitial', 'Full Screen Interstitial'),
                    ('native', 'Native Feed Ad'),
                    ('video', 'Video Ad'),
                    ('poster', 'Poster Ad'),
                    ('sponsored_card', 'Sponsored Card'),
                    ('breaking_strip', 'Breaking Strip'),
                    ('local_listing', 'Local Listing'),
                    ('full_screen', 'Full Screen'),
                    ('bottom_sticky', 'Bottom Sticky'),
                ],
                db_index=True,
                default='banner',
                max_length=20,
            ),
        ),
    ]

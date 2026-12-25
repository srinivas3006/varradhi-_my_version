from django.db import migrations, models


def classify_existing_bookings(apps, schema_editor):
    Booking = apps.get_model('ads', 'AdvertisementBooking')
    for booking in Booking.objects.select_related('area').all().iterator():
        if not booking.area_id:
            scope = 'global'
        else:
            area = booking.area
            has_local_detail = any([area.district, area.city, area.subdistrict, area.village])
            scope = 'local' if has_local_detail else 'state'
        Booking.objects.filter(pk=booking.pk).update(coverage_scope=scope)


class Migration(migrations.Migration):
    dependencies = [
        ('ads', '0006_adbanner_display_duration_seconds'),
    ]

    operations = [
        migrations.AddField(
            model_name='advertisementbooking',
            name='ad_format',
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
        migrations.AddField(
            model_name='advertisementbooking',
            name='coverage_scope',
            field=models.CharField(
                choices=[('global', 'Global'), ('state', 'State'), ('local', 'Local')],
                db_index=True,
                default='global',
                max_length=20,
            ),
        ),
        migrations.RunPython(classify_existing_bookings, migrations.RunPython.noop),
    ]

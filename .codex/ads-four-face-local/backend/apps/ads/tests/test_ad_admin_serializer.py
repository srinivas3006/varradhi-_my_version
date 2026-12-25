from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.ads.admin import AdBannerAdminForm
from apps.ads.models import AdBanner
from apps.ads.serializers import AdBannerAdminSerializer


def _serialize_ad(*, is_active=True, start_date=None, end_date=None):
    ad = AdBanner(
        title='Campaign state test',
        image_url='https://example.com/ad.jpg',
        is_active=is_active,
        start_date=start_date,
        end_date=end_date,
    )
    metrics = {
        str(ad.id): {
            'impression_count': 0,
            'click_count': 0,
            'ctr': 0.0,
        }
    }
    return AdBannerAdminSerializer(ad, context={'ad_metrics': metrics}).data


@pytest.mark.parametrize(
    ('is_active', 'start_offset', 'end_offset', 'expected_status', 'expected_running'),
    [
        (False, -1, 1, 'disabled', False),
        (True, 1, 2, 'scheduled', False),
        (True, -2, -1, 'expired', False),
        (True, -1, 1, 'running', True),
    ],
)
def test_admin_ad_effective_campaign_status(
    is_active,
    start_offset,
    end_offset,
    expected_status,
    expected_running,
):
    now = timezone.now()
    data = _serialize_ad(
        is_active=is_active,
        start_date=now + timedelta(hours=start_offset),
        end_date=now + timedelta(hours=end_offset),
    )

    assert data['effective_status'] == expected_status
    assert data['is_running'] is expected_running


@pytest.mark.django_db
def test_video_ad_metadata_patch_keeps_existing_uploaded_video():
    ad = AdBanner.objects.create(
        title='Existing uploaded video',
        ad_type=AdBanner.AdType.VIDEO,
        placement_zone=AdBanner.PlacementZone.FEED,
        video_file='ads/videos/2026/11/existing.mp4',
    )

    serializer = AdBannerAdminSerializer(
        ad,
        data={'placement_zone': AdBanner.PlacementZone.SPLASH},
        partial=True,
    )

    assert serializer.is_valid(), serializer.errors
    updated_ad = serializer.save()
    assert updated_ad.placement_zone == AdBanner.PlacementZone.SPLASH
    assert updated_ad.video_file.name == 'ads/videos/2026/11/existing.mp4'


@pytest.mark.django_db
def test_video_ad_patch_still_validates_new_upload():
    ad = AdBanner.objects.create(
        title='Video replacement validation',
        ad_type=AdBanner.AdType.VIDEO,
        placement_zone=AdBanner.PlacementZone.FEED,
        video_file='ads/videos/2026/11/existing.mp4',
    )
    invalid_video = SimpleUploadedFile(
        'replacement.mp4',
        b'not a valid video',
        content_type='text/plain',
    )

    serializer = AdBannerAdminSerializer(
        ad,
        data={'video_upload': invalid_video},
        partial=True,
    )

    assert not serializer.is_valid()
    assert 'video_upload' in serializer.errors


@pytest.mark.django_db
def test_django_admin_metadata_edit_keeps_existing_uploaded_video():
    ad = AdBanner.objects.create(
        title='Django admin video edit',
        ad_type=AdBanner.AdType.VIDEO,
        placement_zone=AdBanner.PlacementZone.FEED,
        video_file='ads/videos/2026/11/existing.mp4',
    )
    form = AdBannerAdminForm(
        data={
            'title': ad.title,
            'ad_type': ad.ad_type,
            'placement_zone': AdBanner.PlacementZone.SPLASH,
            'target_scope': ad.target_scope,
            'display_frequency': ad.display_frequency,
            'display_duration_seconds': ad.display_duration_seconds,
            'daily_max_impressions_per_user': ad.daily_max_impressions_per_user,
            'impression_count': ad.impression_count,
            'click_count': ad.click_count,
            'is_active': ad.is_active,
        },
        instance=ad,
    )

    assert form.is_valid(), form.errors
    assert form.save().video_file.name == 'ads/videos/2026/11/existing.mp4'

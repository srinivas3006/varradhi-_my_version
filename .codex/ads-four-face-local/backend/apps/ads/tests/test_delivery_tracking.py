from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ads.models import AdBanner, AdDeliveryEvent, AdExposure, AdOpportunity, AdvertisementArea
from apps.ads.services import AdService
from apps.ads.tracking import record_event

pytestmark = pytest.mark.django_db


@pytest.fixture
def ad():
    cache.clear()
    return AdBanner.objects.create(title='Revenue test', image_url='https://example.com/ad.jpg')


def offer(ad, device='phone'):
    response = APIClient().get('/api/v1/ads/', {'tracking_version': 2}, HTTP_X_DEVICE_ID=device)
    assert response.status_code == 200, response.content
    return next(row for row in response.json()['data'] if row['id'] == str(ad.pk))['tracking']['exposure_id']


def event(ad, kind, exposure=None, device='phone', **extra):
    payload = {'ad_id': str(ad.pk), 'event_type': kind, **extra}
    if exposure:
        payload['exposure_id'] = exposure
    return APIClient().post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID=device)


@pytest.mark.parametrize('base', ['/api/v1/ads/admin/', '/admin/api/ads/'])
@pytest.mark.parametrize('history', ['none', 'offer', 'rendered'])
def test_admin_delete_archives_creative_and_preserves_delivery_history(ad, admin_user, base, history):
    exposure = offer(ad) if history != 'none' else None
    if history == 'rendered':
        assert event(ad, 'impression', exposure).status_code == 200
        assert event(ad, 'click', exposure).status_code == 200
    before_events = list(AdDeliveryEvent.objects.filter(ad=ad).values_list('pk', flat=True))
    before_offers = list(AdExposure.objects.filter(ad=ad).values_list('pk', flat=True))
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.delete(f'{base}{ad.pk}/')

    assert response.status_code == 204, response.content
    assert not response.content
    assert not AdBanner.objects.filter(pk=ad.pk).exists()
    archived = AdBanner.all_objects.get(pk=ad.pk)
    assert archived.deleted_at is not None
    assert archived.is_active is False
    assert archived.impression_count == (1 if history == 'rendered' else 0)
    assert archived.click_count == (1 if history == 'rendered' else 0)
    assert list(AdDeliveryEvent.objects.filter(ad=ad).values_list('pk', flat=True)) == before_events
    assert list(AdExposure.objects.filter(ad=ad).values_list('pk', flat=True)) == before_offers
    assert client.get(f'{base}{ad.pk}/').status_code == 404
    assert client.patch(f'{base}{ad.pk}/', {'is_active': True}, format='json').status_code == 404
    assert client.delete(f'{base}{ad.pk}/').status_code == 404
    assert str(ad.pk) not in {row['id'] for row in client.get(base).json()['data']}
    public = APIClient().get('/api/v1/ads/', {'tracking_version': 2}, HTTP_X_DEVICE_ID='phone')
    assert str(ad.pk) not in {row['id'] for row in public.json()['data']}
    if exposure:
        assert event(ad, 'impression', exposure).status_code == 404


def test_guest_cannot_delete_creative(ad):
    assert APIClient().delete(f'/api/v1/ads/admin/{ad.pk}/').status_code in (401, 403)
    ad.refresh_from_db()
    assert ad.deleted_at is None
    assert ad.is_active is True


def test_exposure_events_are_idempotent_and_separate(ad):
    exposure = offer(ad)
    assert event(ad, 'impression', exposure).json()['data']['recorded'] is True
    assert event(ad, 'impression', exposure).json()['data']['recorded'] is False
    assert event(ad, 'viewability', exposure, visible_fraction=.5, visible_duration_ms=1000).status_code == 200
    assert event(ad, 'viewability', exposure, visible_fraction=.5, visible_duration_ms=1000).json()['data']['recorded'] is False
    assert event(ad, 'click', exposure).json()['data']['recorded'] is True
    assert event(ad, 'click', exposure).json()['data']['recorded'] is False
    ad.refresh_from_db()
    assert (ad.impression_count, ad.viewable_impression_count, ad.click_count) == (1, 1, 1)
    assert ad.verified_impression_count == 1
    assert ad.legacy_impression_count == 0


def test_independent_exposures_count_independently(ad):
    first = offer(ad)
    second = offer(ad)
    event(ad, 'impression', first)
    event(ad, 'impression', second)
    ad.refresh_from_db()
    assert ad.impression_count == 2


def test_legacy_events_are_durable_but_unverified(ad):
    event(ad, 'impression')
    event(ad, 'viewability')
    assert event(ad, 'impression').json()['data']['recorded'] is False
    ad.refresh_from_db()
    assert ad.impression_count == ad.legacy_impression_count == 1
    assert ad.viewable_impression_count == ad.verified_impression_count == 0


@pytest.mark.parametrize('mutation', ['actor', 'campaign', 'expired', 'creative', 'zone'])
def test_invalid_exposure_binding_is_rejected(ad, mutation):
    exposure = offer(ad)
    device = 'phone'
    if mutation == 'actor':
        device = 'other-phone'
    elif mutation == 'campaign':
        ad = AdBanner.objects.create(title='Other', image_url='https://example.com/other.jpg')
    elif mutation == 'expired':
        AdExposure.objects.filter(pk=exposure).update(expires_at=timezone.now() - timedelta(seconds=1))
    elif mutation == 'creative':
        AdBanner.objects.filter(pk=ad.pk).update(image_url='https://example.com/replaced.jpg')
    elif mutation == 'zone':
        AdBanner.objects.filter(pk=ad.pk).update(placement_zone='splash')
    assert event(ad, 'impression', exposure, device=device).status_code == 400
    assert not AdDeliveryEvent.objects.exists()


def test_viewability_threshold_and_order(ad):
    exposure = offer(ad)
    assert event(ad, 'click', exposure).status_code == 400
    assert event(ad, 'viewability', exposure, visible_fraction=.49, visible_duration_ms=3000).status_code == 400
    assert event(ad, 'viewability', exposure, visible_fraction=.9, visible_duration_ms=999).status_code == 400
    assert event(ad, 'viewability', exposure, visible_fraction=.9, visible_duration_ms=1000).status_code == 200
    event(ad, 'impression', exposure)
    ad.refresh_from_db()
    assert ad.impression_count == ad.viewable_impression_count == 1


def test_video_viewability_requires_two_seconds(ad):
    ad.ad_type = 'video'
    ad.video_url = 'https://example.com/video.mp4'
    ad.save()
    exposure = offer(ad)
    assert event(ad, 'viewability', exposure, visible_fraction=.5, visible_duration_ms=1000).status_code == 400
    assert event(ad, 'viewability', exposure, visible_fraction=.5, visible_duration_ms=2000).status_code == 200


def test_missing_ad_and_inactive_campaign_rejected(ad):
    response = APIClient().post('/api/v1/ads/event/', {
        'ad_id': str(uuid4()), 'event_type': 'impression',
    }, format='json')
    assert response.status_code == 404
    ad.is_active = False
    ad.save()
    assert event(ad, 'impression').status_code == 400


def test_cache_rechecks_expiry_disable_and_scheduled_start(ad):
    future = AdBanner.objects.create(title='Scheduled', image_url='https://example.com/a.jpg',
                                     start_date=timezone.now() + timedelta(minutes=1))
    assert [item.pk for item in AdService.get_active_ads('feed')] == [ad.pk]
    AdBanner.objects.filter(pk=ad.pk).update(is_active=False)
    with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(minutes=2)):
        assert [item.pk for item in AdService.get_active_ads('feed')] == [future.pk]
    AdBanner.objects.filter(pk=future.pk).update(end_date=timezone.now() - timedelta(minutes=1))
    assert AdService.get_active_ads('feed') == []


def test_district_only_reader_does_not_receive_city_or_village_ads(ad):
    district = AdvertisementArea.objects.create(name='District', state='Telangana', district='Suryapet')
    city = AdvertisementArea.objects.create(name='City', state='Telangana', district='Suryapet', city='Suryapet')
    village = AdvertisementArea.objects.create(name='Village', state='Telangana', district='Suryapet', village='Kesaram')
    campaigns = [AdBanner.objects.create(title=area.name, image_url='https://example.com/a.jpg',
                                        target_scope='area', area=area) for area in [district, city, village]]
    assert {item.pk for item in AdService.get_active_ads('feed', state='Telangana', district='Suryapet')} == {
        ad.pk, campaigns[0].pk,
    }


def test_legacy_sync_is_incremental_and_does_not_delete_concurrent_events(ad):
    cache.set(f'ad:{ad.pk}:impressions', 3, timeout=None)
    assert AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions'] == 3
    assert AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions'] == 0
    cache.incr(f'ad:{ad.pk}:impressions', 2)
    assert AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions'] == 2
    ad.refresh_from_db()
    assert ad.impression_count == 5
    assert cache.get(f'ad:{ad.pk}:impressions') == 5
    assert AdService.live_metrics_for_ads([ad])[str(ad.pk)]['impression_count'] == 5


def test_counter_failure_rolls_back_event_and_can_retry(ad):
    actor = AdService.actor_hash('device:phone')
    with patch('django.db.models.query.QuerySet.update', side_effect=RuntimeError('database error')):
        with pytest.raises(RuntimeError):
            record_event(str(ad.pk), 'impression', actor)
    assert not AdDeliveryEvent.objects.exists()
    assert record_event(str(ad.pk), 'impression', actor) is True
    ad.refresh_from_db()
    assert ad.impression_count == 1


def test_exposure_event_database_uniqueness(ad):
    exposure = AdExposure.objects.get(pk=offer(ad))
    AdDeliveryEvent.objects.create(ad=ad, exposure=exposure, actor_hash='actor', event_type='impression')
    with pytest.raises(IntegrityError), transaction.atomic():
        AdDeliveryEvent.objects.create(ad=ad, exposure=exposure, actor_hash='actor', event_type='impression')


def test_real_slot_fill_and_no_impression_on_inventory_fetch(ad):
    offer(ad)
    assert not AdOpportunity.objects.exists()
    client = APIClient()
    for zone in ['feed', 'splash']:
        response = client.post('/api/v1/ads/decision/', {
            'placement_zone': zone, 'tracking_version': 2,
        }, format='json', HTTP_X_DEVICE_ID='phone')
        assert response.status_code == 200, response.content
    assert not AdDeliveryEvent.objects.exists()
    assert AdService.campaign_health()['fill_rate'] == 50


def test_no_opportunities_means_unknown_fill_not_100_percent(ad):
    assert AdService.campaign_health()['fill_rate'] is None


def test_v2_requires_stable_identity(ad):
    assert APIClient().get('/api/v1/ads/', {'tracking_version': 2}).status_code == 400


def test_v2_event_without_exposure_cannot_silently_downgrade(ad):
    assert event(ad, 'impression', tracking_version=2).status_code == 400


def test_exposure_required_rollout_switch(ad, settings):
    settings.ADS_REQUIRE_EXPOSURE_IDS = True
    assert event(ad, 'impression').status_code == 400
    assert event(ad, 'impression', offer(ad)).status_code == 200


def test_offer_lifetime_does_not_exceed_campaign_end(ad):
    ad.end_date = timezone.now() + timedelta(minutes=5)
    ad.save()
    assert AdExposure.objects.get(pk=offer(ad)).expires_at == ad.end_date


def test_mandal_only_reader_does_not_receive_village_inventory(ad):
    area = AdvertisementArea.objects.create(name='Village', state='Telangana', district='Suryapet',
                                             subdistrict='Mothey', village='Kesaram')
    local = AdBanner.objects.create(title='Village offer', image_url='https://example.com/a.jpg',
                                    target_scope='area', area=area)
    result = AdService.get_active_ads('feed', state='Telangana', district='Suryapet', subdistrict='Mothey')
    assert local.pk not in {row.pk for row in result}


def test_city_is_not_fabricated_as_district(ad):
    area = AdvertisementArea.objects.create(name='Town', state='Telangana', district='Suryapet', city='Kodad')
    local = AdBanner.objects.create(title='City offer', image_url='https://example.com/a.jpg',
                                    target_scope='area', area=area)
    result = AdService.get_active_ads('feed', state='Telangana', city='Kodad')
    assert local.pk in {row.pk for row in result}


def test_sync_rolls_back_checkpoint_and_retries_safely(ad):
    cache.set(f'ad:{ad.pk}:impressions', 5, timeout=None)
    with patch('django.db.models.query.QuerySet.update', side_effect=RuntimeError('failed')):
        with pytest.raises(RuntimeError):
            AdService.sync_metrics_from_cache(str(ad.pk))
    ad.refresh_from_db()
    assert ad.legacy_cache_impressions_imported == ad.impression_count == 0
    assert AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions'] == 5


def test_new_increment_during_legacy_snapshot_survives(ad):
    key = f'ad:{ad.pk}:impressions'
    cache.set(key, 3, timeout=None)
    original = cache.get

    def snapshot(key_read, *args, **kwargs):
        value = original(key_read, *args, **kwargs)
        if key_read == key:
            cache.incr(key, 2)
        return value

    with patch.object(cache, 'get', side_effect=snapshot):
        assert AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions'] == 3
    assert AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions'] == 2


def test_retention_preview_and_purge_preserve_totals(ad):
    from django.core.management import call_command
    from io import StringIO

    exposure = offer(ad)
    event(ad, 'impression', exposure)
    old = timezone.now() - timedelta(days=100)
    AdDeliveryEvent.objects.update(created_at=old)
    AdExposure.objects.update(created_at=old, expires_at=old)
    call_command('purge_ad_tracking', stdout=StringIO())
    assert AdDeliveryEvent.objects.exists()
    call_command('purge_ad_tracking', execute=True, stdout=StringIO())
    assert not AdDeliveryEvent.objects.exists()
    assert not AdExposure.objects.exists()
    ad.refresh_from_db()
    assert ad.impression_count == 1


def test_django_admin_sync_and_reset_use_safe_accounting(ad):
    from django.contrib import admin
    from apps.ads.admin import AdBannerAdmin

    model_admin = AdBannerAdmin(AdBanner, admin.site)
    cache.set(f'ad:{ad.pk}:impressions', 3, timeout=None)
    with patch.object(model_admin, 'message_user'):
        model_admin.sync_metrics_from_redis(None, AdBanner.objects.filter(pk=ad.pk))
        model_admin.sync_metrics_from_redis(None, AdBanner.objects.filter(pk=ad.pk))
        ad.refresh_from_db()
        assert ad.impression_count == 3
        model_admin.reset_metrics(None, AdBanner.objects.filter(pk=ad.pk))
    ad.refresh_from_db()
    assert ad.impression_count == 0
    assert AdService.live_metrics_for_ads([ad])[str(ad.pk)]['impression_count'] == 0


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_exposure_retries_count_once(ad):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import connection, close_old_connections

    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row-lock semantics.')
    exposure = offer(ad)

    def send(_):
        close_old_connections()
        try:
            return record_event(str(ad.pk), 'impression', AdService.actor_hash('device:phone'), exposure_id=exposure)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, range(2))) == [False, True]
    ad.refresh_from_db()
    assert ad.impression_count == 1


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_legacy_imports_count_once(ad):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import connection, close_old_connections

    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row-lock semantics.')
    cache.set(f'ad:{ad.pk}:impressions', 3, timeout=None)

    def sync(_):
        close_old_connections()
        try:
            return AdService.sync_metrics_from_cache(str(ad.pk))['synced_impressions']
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(sync, range(2))) == 3
    ad.refresh_from_db()
    assert ad.impression_count == 3

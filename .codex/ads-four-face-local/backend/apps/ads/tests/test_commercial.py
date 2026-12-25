import hashlib
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ads.campaigns import campaign_report
from apps.ads.models import (AdBanner, AdCampaign, AdConversion, AdCreativeVariant, AdExposure,
                             AdInvoice, AdOpportunity, Advertiser, AdvertisementArea)
from apps.ads.tracking import issue_exposures, record_event

pytestmark = pytest.mark.django_db
BASE = '/admin/api/ads/'


@pytest.fixture
def admin_client(django_user_model):
    user = django_user_model.objects.create_user(email='commercial@example.com', password='secret', is_admin=True)
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def campaign():
    cache.clear()
    advertiser = Advertiser.objects.create(name='Test advertiser')
    return AdCampaign.objects.create(advertiser=advertiser, name='Test campaign', status='active',
        approved_at=timezone.now(), start_date=timezone.now() - timedelta(days=1),
        end_date=timezone.now() + timedelta(days=1), require_payment=False, pacing='asap')


@pytest.fixture
def creative(campaign):
    return AdBanner.objects.create(campaign=campaign, title='Creative', image_url='https://example.com/a.jpg',
                                    destination_url='https://example.com/shop')


def offers(creative, actor='phone', **kwargs):
    return issue_exposures([creative], actor, **kwargs)


def exposure(creative, actor='phone', **kwargs):
    return offers(creative, actor, **kwargs)[str(creative.pk)]['exposure_id']


def test_commercial_routes_admin_only():
    for resource in ('advertisers', 'campaigns', 'variants', 'invoices', 'payments'):
        assert APIClient().get(f'{BASE}{resource}/').status_code in (401, 403)


def test_existing_banners_unchanged_but_managed_requires_v2(creative):
    old = AdBanner.objects.create(title='Old', image_url='https://example.com/old.jpg')
    client = APIClient()
    data = client.get('/api/v1/ads/').json()['data']
    assert [row['id'] for row in data] == [str(old.pk)]
    data = client.get('/api/v1/ads/', {'tracking_version': 2}, HTTP_X_DEVICE_ID='phone').json()['data']
    assert {row['id'] for row in data} == {str(old.pk), str(creative.pk)}


@pytest.mark.parametrize('change', ['paused', 'advertiser', 'funding', 'future', 'expired', 'approval'])
def test_ineligible_campaign_cannot_issue(creative, campaign, change):
    if change == 'paused':
        campaign.status = 'paused'
    elif change == 'advertiser':
        campaign.advertiser.is_active = False
        campaign.advertiser.save()
    elif change == 'funding':
        campaign.require_payment, campaign.contracted_amount = True, Decimal('100')
    elif change == 'future':
        campaign.start_date = timezone.now() + timedelta(hours=1)
    elif change == 'expired':
        campaign.end_date = timezone.now() - timedelta(hours=1)
    else:
        campaign.approved_at = None
    campaign.save()
    assert offers(creative) == {}


def test_language_category_and_brand_safety(creative, campaign):
    campaign.languages, campaign.categories, campaign.excluded_categories = ['te'], ['sports'], ['crime']
    campaign.save()
    assert not offers(creative)
    assert not offers(creative, language='en', category='sports')
    assert not offers(creative, language='te', category='crime')
    assert offers(creative, language='te', category='sports')


def test_reservations_prevent_goal_overdelivery_and_expire(creative, campaign):
    campaign.impression_goal = 1
    campaign.save()
    first = exposure(creative)
    assert not offers(creative, 'second')
    AdExposure.objects.filter(pk=first).update(expires_at=timezone.now() - timedelta(seconds=1))
    second = exposure(creative, 'second')
    record_event(creative.pk, 'impression', 'second', exposure_id=second)
    assert not offers(creative, 'third')
    campaign.refresh_from_db()
    assert campaign.delivered_impressions == 1
    assert campaign.daily_delivery.get().impressions == 1


def test_daily_cap_and_even_pacing(creative, campaign):
    campaign.daily_impression_goal = 1
    campaign.save()
    assert offers(creative)
    assert not offers(creative, 'second')
    AdExposure.objects.all().delete()
    campaign.daily_impression_goal = 0
    campaign.impression_goal, campaign.pacing = 10, 'even'
    campaign.start_date = timezone.now() - timedelta(seconds=1)
    campaign.end_date = timezone.now() + timedelta(days=1)
    campaign.save()
    assert offers(creative)
    assert not offers(creative, 'second')


def test_pause_invalidates_outstanding_offer(creative, campaign):
    offer = exposure(creative)
    campaign.status = 'paused'
    campaign.save()
    with pytest.raises(Exception, match='not eligible'):
        record_event(creative.pk, 'impression', 'phone', exposure_id=offer)


def test_managed_rejects_legacy_event(creative):
    with pytest.raises(Exception, match='require tracking v2'):
        record_event(creative.pk, 'impression', 'phone')


def test_variant_assignment_stable_and_revision_bound(creative):
    variant = AdCreativeVariant.objects.create(ad=creative, name='A', status='approved',
        image_url='https://example.com/variant.jpg', destination_url='https://example.com/offer')
    first, second = offers(creative), offers(creative)
    assert first[str(creative.pk)]['variant_id'] == second[str(creative.pk)]['variant_id'] == str(variant.pk)
    assert first[str(creative.pk)]['creative']['image_url'] == variant.image_url
    variant.image_url = 'https://example.com/replaced.jpg'
    variant.save()
    with pytest.raises(Exception, match='Creative changed'):
        record_event(creative.pk, 'impression', 'phone', exposure_id=first[str(creative.pk)]['exposure_id'])


def test_draft_variants_not_served(creative):
    AdCreativeVariant.objects.create(ad=creative, name='Draft')
    assert not offers(creative)


def test_incompatible_variants_not_served_after_format_change(creative):
    AdCreativeVariant.objects.create(ad=creative, name='Image', status='approved', image_url='https://example.com/a.jpg')
    creative.ad_type, creative.video_url = 'video', 'https://example.com/a.mp4'
    creative.save()
    assert not offers(creative)


def test_variant_urls_are_returned_in_public_response(creative):
    variant = AdCreativeVariant.objects.create(ad=creative, name='A', status='approved',
        image_url='https://example.com/variant.jpg', destination_url='https://example.com/offer')
    response = APIClient().get('/api/v1/ads/', {'tracking_version': 2}, HTTP_X_DEVICE_ID='phone')
    row = response.json()['data'][0]
    assert row['image_url'] == variant.image_url
    assert row['destination_url'] == variant.destination_url


def test_video_milestones_and_watch_time(creative):
    creative.ad_type, creative.video_url = 'video', 'https://example.com/a.mp4'
    creative.save()
    offer = exposure(creative)
    record_event(creative.pk, 'impression', 'phone', exposure_id=offer)
    for kind, watched in [('video_start', 0), ('video_25', 2500), ('video_50', 5000),
                          ('video_75', 7500), ('video_complete', 10000)]:
        assert record_event(creative.pk, kind, 'phone', exposure_id=offer, video_duration_ms=10000,
                            position_ms=watched, watch_time_ms=watched)
        assert not record_event(creative.pk, kind, 'phone', exposure_id=offer, video_duration_ms=10000,
                                position_ms=watched, watch_time_ms=watched)
    assert AdExposure.objects.get(pk=offer).watch_time_ms == 10000
    assert campaign_report(creative.campaign)['watch_time_ms'] == 10000


def test_video_completion_rejects_seek_without_watch_time(creative):
    creative.ad_type, creative.video_url = 'video', 'https://example.com/a.mp4'
    creative.save()
    offer = exposure(creative)
    record_event(creative.pk, 'impression', 'phone', exposure_id=offer)
    with pytest.raises(Exception, match='sufficient playback'):
        record_event(creative.pk, 'video_complete', 'phone', exposure_id=offer, video_duration_ms=10000,
                      position_ms=10000, watch_time_ms=100)


def test_manual_invoice_payment_and_void(admin_client, creative, campaign):
    campaign.require_payment, campaign.contracted_amount = True, Decimal('100')
    campaign.save()
    invoice = admin_client.post(f'{BASE}invoices/', {'campaign': str(campaign.pk), 'number': 'INV-1',
                                'amount': '100.00', 'currency': 'INR'}, format='json')
    assert invoice.status_code == 201, invoice.content
    invoice_id = invoice.json()['data']['id']
    assert not offers(creative)
    payment = admin_client.post(f'{BASE}payments/', {'invoice': invoice_id, 'reference': 'BANK-1',
                                'amount': '100.00'}, format='json')
    assert payment.status_code == 201, payment.content
    assert payment.json()['data']['provider_verified'] is False
    assert offers(creative)
    assert admin_client.patch(f'{BASE}invoices/{invoice_id}/', {'amount': '101.00'}, format='json').status_code == 400
    assert admin_client.post(f'{BASE}payments/', {'invoice': invoice_id, 'reference': 'BANK-2',
                             'amount': '.01'}, format='json').status_code == 400
    payment_id = payment.json()['data']['id']
    assert admin_client.post(f'{BASE}payments/{payment_id}/void/', {'reason': 'Mistaken record'}, format='json').status_code == 200
    assert not offers(creative)
    assert campaign_report(campaign)['manually_recorded_payments'] == '0'


def test_campaign_activation_and_audit(admin_client, campaign, creative):
    campaign.status, campaign.approved_at = 'draft', None
    campaign.save()
    response = admin_client.patch(f'{BASE}campaigns/{campaign.pk}/', {'status': 'active'}, format='json')
    assert response.status_code == 200, response.content
    campaign.refresh_from_db()
    assert campaign.approved_by_id
    assert campaign.audit.count() == 1
    assert admin_client.delete(f'{BASE}campaigns/{campaign.pk}/').status_code == 405


def test_unfunded_activation_rejected(admin_client, campaign, creative):
    campaign.status, campaign.require_payment, campaign.contracted_amount = 'draft', True, Decimal('50')
    campaign.save()
    assert admin_client.patch(f'{BASE}campaigns/{campaign.pk}/', {'status': 'active'}, format='json').status_code == 400


def test_reporting_forecast_and_disabled_fallback(admin_client, campaign, creative):
    assert admin_client.get(f'{BASE}campaigns/{campaign.pk}/report/?days=0').status_code == 400
    assert admin_client.get(f'{BASE}campaigns/{campaign.pk}/forecast/').json()['data']['status'] == 'insufficient_data'
    for i in range(50):
        AdOpportunity.objects.create(placement_zone='feed', actor_hash=str(i % 5), filled=False)
    result = admin_client.get(f'{BASE}campaigns/{campaign.pk}/forecast/').json()['data']
    assert result['actors'] == 5 and result['status'] == 'estimate'
    response = APIClient().post('/api/v1/ads/decision/', {'tracking_version': 2}, format='json', HTTP_X_DEVICE_ID='phone')
    assert response.status_code == 200, response.content
    assert response.json()['data']['fallback']['enabled'] is False


def test_conversion_key_auth_click_and_idempotency(admin_client, creative, campaign):
    response = admin_client.post(f'{BASE}advertisers/{campaign.advertiser_id}/conversion-key/')
    assert response.status_code == 200, response.content
    key = response.json()['data']['key']
    campaign.advertiser.refresh_from_db()
    assert campaign.advertiser.conversion_key_hash == hashlib.sha256(key.encode()).hexdigest()
    offer = exposure(creative)
    payload = {'advertiser_id': str(campaign.advertiser_id), 'exposure_id': offer,
               'external_id': 'ORDER-1', 'event_type': 'purchase', 'value': '50', 'currency': 'INR'}
    client = APIClient()
    assert client.post('/api/v1/ads/conversions/', payload, format='json').status_code == 403
    assert client.post('/api/v1/ads/conversions/', payload, format='json', HTTP_X_AD_CONVERSION_KEY=key).status_code == 400
    record_event(creative.pk, 'impression', 'phone', exposure_id=offer)
    record_event(creative.pk, 'click', 'phone', exposure_id=offer)
    assert client.post('/api/v1/ads/conversions/', payload, format='json', HTTP_X_AD_CONVERSION_KEY=key).status_code == 201
    assert client.post('/api/v1/ads/conversions/', payload, format='json', HTTP_X_AD_CONVERSION_KEY=key).json()['data']['recorded'] is False
    payload['value'] = '51'
    assert client.post('/api/v1/ads/conversions/', payload, format='json', HTTP_X_AD_CONVERSION_KEY=key).status_code == 400
    assert AdConversion.objects.count() == 1


def test_click_through_bound_destination(creative):
    from apps.ads.services import AdService
    actor = AdService.actor_hash('device:phone')
    offer = exposure(creative, actor)
    record_event(creative.pk, 'impression', actor, exposure_id=offer)
    client = APIClient()
    response = client.post('/api/v1/ads/click-through/', {'exposure_id': offer}, format='json', HTTP_X_DEVICE_ID='other')
    assert response.status_code == 400
    response = client.post('/api/v1/ads/click-through/', {'exposure_id': offer}, format='json', HTTP_X_DEVICE_ID='phone')
    assert response.status_code == 200, response.content
    assert response.json()['data']['destination_url'] == creative.destination_url


@pytest.mark.parametrize('amount', ['0', '-1'])
def test_nonpositive_invoice_rejected(admin_client, campaign, amount):
    assert admin_client.post(f'{BASE}invoices/', {'campaign': str(campaign.pk), 'number': amount,
                             'amount': amount}, format='json').status_code == 400


def test_report_api_and_variant_dimensions(admin_client, creative, campaign):
    offer = exposure(creative)
    record_event(creative.pk, 'impression', 'phone', exposure_id=offer)
    record_event(creative.pk, 'click', 'phone', exposure_id=offer)
    response = admin_client.get(f'{BASE}campaigns/{campaign.pk}/report/')
    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert (data['rendered'], data['clicks'], data['unique_reach']) == (1, 1, 1)
    assert data['by_variant'][0]['rendered'] == data['by_variant'][0]['clicks'] == 1
    assert data['by_day'][0]['impressions'] == 1


def test_location_forecast_and_area_id_offer(admin_client, creative, campaign):
    area = AdvertisementArea.objects.create(name='Mancherial', state='Telangana', district='Mancherial')
    creative.target_scope, creative.area = 'area', area
    creative.save()
    response = APIClient().get('/api/v1/ads/', {'tracking_version': 2, 'area_id': str(area.pk)}, HTTP_X_DEVICE_ID='phone')
    assert response.status_code == 200, response.content
    assert len(response.json()['data']) == 1
    for i in range(50):
        AdOpportunity.objects.create(placement_zone='feed', actor_hash=str(i % 5), filled=False,
                                     location={'state': 'Telangana', 'district': 'Hyderabad'})
    assert admin_client.get(f'{BASE}campaigns/{campaign.pk}/forecast/').json()['data']['opportunities'] == 0
    AdOpportunity.objects.update(location={'state': 'Telangana', 'district': 'Mancherial'})
    assert admin_client.get(f'{BASE}campaigns/{campaign.pk}/forecast/').json()['data']['opportunities'] == 50


def test_currency_and_active_reservation_changes_blocked(admin_client, campaign, creative):
    AdInvoice.objects.create(campaign=campaign, number='LOCK', amount=10)
    assert admin_client.patch(f'{BASE}campaigns/{campaign.pk}/', {'currency': 'USD'}, format='json').status_code == 400
    exposure(creative)
    assert admin_client.patch(f'{BASE}campaigns/{campaign.pk}/', {'impression_goal': 1}, format='json').status_code == 400


def test_variant_approval_validates_media_and_weights(admin_client, creative):
    base = {'ad': str(creative.pk), 'name': 'Invalid', 'status': 'approved'}
    assert admin_client.post(f'{BASE}variants/', base, format='json').status_code == 400
    base.update(image_url='https://example.com/a.jpg', weight=0)
    assert admin_client.post(f'{BASE}variants/', base, format='json').status_code == 400


def test_video_event_api_and_invalid_legacy(creative):
    from apps.ads.services import AdService
    creative.ad_type, creative.video_url = 'video', 'https://example.com/a.mp4'
    creative.save()
    actor = AdService.actor_hash('device:phone')
    offer = exposure(creative, actor)
    record_event(creative.pk, 'impression', actor, exposure_id=offer)
    payload = {'ad_id': str(creative.pk), 'exposure_id': offer, 'event_type': 'video_25',
               'video_duration_ms': 10000, 'position_ms': 2500, 'watch_time_ms': 2500}
    client = APIClient()
    response = client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='phone')
    assert response.status_code == 200, response.content
    del payload['exposure_id']
    assert client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='phone').status_code == 400


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_offer_reservations(creative, campaign):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections, connection
    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row-lock semantics.')
    campaign.impression_goal = 1
    campaign.save()
    # Separate banners share the same campaign lock and impression goal.
    other = AdBanner.objects.create(campaign=campaign, title='Second', image_url='https://example.com/b.jpg')

    def reserve(ad):
        close_old_connections()
        try:
            return len(offers(ad))
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(reserve, [creative, other])) == 1


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_payment_records(campaign, django_user_model):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections, connection
    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row-lock semantics.')
    invoice = AdInvoice.objects.create(campaign=campaign, number='RACE', amount=100)
    admin = django_user_model.objects.create_user(email='race@example.com', password='secret', is_admin=True)

    def pay(index):
        close_old_connections()
        try:
            client = APIClient()
            client.force_authenticate(admin)
            return client.post(f'{BASE}payments/', {'invoice': str(invoice.pk), 'reference': f'RACE-{index}',
                               'amount': '100.00'}, format='json').status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(pay, range(2))) == [201, 400]

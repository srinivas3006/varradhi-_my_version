from decimal import Decimal

import pytest
from django.contrib import admin
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ads.models import AdBanner, AdvertisementArea, AdvertisementBooking, AdvertisementPricing


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()


def _area(name='Hyderabad', **overrides):
    data = {
        'name': name,
        'state': 'Telangana',
        'district': 'Hyderabad',
        'city': 'Hyderabad',
        'is_active': True,
        'sort_order': 0,
    }
    data.update(overrides)
    return AdvertisementArea.objects.create(**data)


def _pricing(ad_type='local', duration_days=7, price='1500.00', area=None, **overrides):
    data = {
        'ad_type': ad_type,
        'area': area,
        'duration_days': duration_days,
        'price': Decimal(price),
        'currency': 'INR',
        'is_active': True,
    }
    data.update(overrides)
    return AdvertisementPricing.objects.create(**data)


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client



def _mp4_upload(name='campaign.mp4'):
    return SimpleUploadedFile(
        name,
        b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isomVARADHI',
        content_type='video/mp4',
    )


@pytest.mark.django_db
def test_guest_can_list_active_areas_and_ordering():
    _area('Warangal', sort_order=2)
    _area('Hyderabad', sort_order=1)
    _area('Hidden', is_active=False, sort_order=0)

    response = APIClient().get('/api/v1/ads/areas/')

    assert response.status_code == 200
    body = response.json()
    assert [item['name'] for item in body['data']] == ['Hyderabad', 'Warangal']
    assert body['errors'] is None


@pytest.mark.django_db
def test_guest_can_get_local_pricing_with_area_id():
    area = _area()
    _pricing(area=area)

    response = APIClient().get('/api/v1/ads/pricing/', {'ad_type': 'local', 'area_id': str(area.id), 'duration_days': 7})

    assert response.status_code == 200
    data = response.json()['data']
    assert data['ad_type'] == 'local'
    assert data['area']['name'] == 'Hyderabad'
    assert data['duration_days'] == 7
    assert data['price'] == '1500.00'
    assert data['currency'] == 'INR'


@pytest.mark.django_db
def test_local_pricing_requires_area_id():
    response = APIClient().get('/api/v1/ads/pricing/', {'ad_type': 'local', 'duration_days': 7})

    assert response.status_code == 400
    assert response.json()['errors']['details']['area_id'][0] == 'area_id is required for local advertisements.'


@pytest.mark.django_db
def test_guest_can_get_main_pricing_without_area_id():
    _pricing(ad_type='main', area=None, price='5000.00')

    response = APIClient().get('/api/v1/ads/pricing/', {'ad_type': 'main', 'duration_days': 7})

    assert response.status_code == 200
    data = response.json()['data']
    assert data['ad_type'] == 'main'
    assert data['area'] is None
    assert data['price'] == '5000.00'


@pytest.mark.django_db
def test_guest_can_list_pricing_options_grouped_by_type():
    hyderabad = _area('Hyderabad', sort_order=2)
    vikarabad = _area('Vikarabad', district='Vikarabad', city='Vikarabad', sort_order=1)
    inactive_area = _area('Hidden', is_active=False, sort_order=0)
    _pricing(ad_type='main', area=None, duration_days=7, price='5000.00')
    _pricing(ad_type='main', area=None, duration_days=30, price='15000.00')
    _pricing(area=hyderabad, duration_days=7, price='1500.00')
    _pricing(area=vikarabad, duration_days=7, price='1200.00')
    _pricing(area=vikarabad, duration_days=45, price='6000.00')
    _pricing(area=inactive_area, duration_days=7, price='1000.00')
    _pricing(area=_area('Zero Price'), duration_days=7, price='0.00')
    _pricing(area=_area('Inactive Price'), duration_days=7, price='999.00', is_active=False)

    response = APIClient().get('/api/v1/ads/pricing/options/')

    assert response.status_code == 200
    data = response.json()['data']
    assert data['main'] == [
        {'duration_days': 7, 'price': '5000.00', 'currency': 'INR'},
        {'duration_days': 30, 'price': '15000.00', 'currency': 'INR'},
    ]
    assert [row['area']['name'] for row in data['local']] == ['Vikarabad', 'Hyderabad']
    assert data['local'][0]['options'] == [
        {'duration_days': 7, 'price': '1200.00', 'currency': 'INR'},
        {'duration_days': 45, 'price': '6000.00', 'currency': 'INR'},
    ]
    assert data['local'][1]['options'] == [
        {'duration_days': 7, 'price': '1500.00', 'currency': 'INR'},
    ]


@pytest.mark.django_db
def test_pricing_options_returns_empty_groups_when_no_active_prices():
    _pricing(ad_type='main', area=None, duration_days=7, price='5000.00', is_active=False)
    _pricing(area=_area('Hidden', is_active=False), duration_days=7, price='1500.00')

    response = APIClient().get('/api/v1/ads/pricing/options/')

    assert response.status_code == 200
    data = response.json()['data']
    assert data['main'] == []
    assert data['local'] == []
    assert data['coverage_options'] == {'global': [], 'state': [], 'local': []}
    assert any(item['value'] == 'video' for item in data['ad_formats'])


@pytest.mark.django_db
def test_pricing_options_group_state_and_local_areas():
    state_area = _area('Andhra Pradesh', state='Andhra Pradesh', district='', city='')
    district_area = _area('Guntur', state='Andhra Pradesh', district='Guntur', city='')
    _pricing(area=state_area)
    _pricing(area=district_area)

    response = APIClient().get('/api/v1/ads/pricing/options/')

    assert response.status_code == 200
    options = response.json()['data']['coverage_options']
    assert [item['area']['name'] for item in options['state']] == ['Andhra Pradesh']
    assert [item['area']['name'] for item in options['local']] == ['Guntur']
    assert options['state'][0]['area']['coverage_level'] == 'state'


@pytest.mark.django_db
def test_invalid_duration_returns_400():
    response = APIClient().get('/api/v1/ads/pricing/', {'ad_type': 'main', 'duration_days': 0})

    assert response.status_code == 400
    assert 'duration_days' in response.json()['errors']['details']


@pytest.mark.django_db
def test_missing_pricing_returns_404():
    response = APIClient().get('/api/v1/ads/pricing/', {'ad_type': 'main', 'duration_days': 7})

    assert response.status_code == 404
    assert response.json()['errors']['message'] == 'Advertisement pricing not found.'


@pytest.mark.django_db
def test_guest_can_create_local_booking_with_whatsapp_url(settings):
    settings.ADS_WHATSAPP_PHONE = '+91 99999 88888'
    area = _area()
    _pricing(area=area)
    payload = {
        'advertiser_name': 'Ravi',
        'phone': '9876543210',
        'business_name': 'Ravi Mobiles',
        'ad_type': 'local',
        'area_id': str(area.id),
        'duration_days': 7,
        'message': 'Need banner ad in Hyderabad',
    }

    response = APIClient().post('/api/v1/ads/bookings/', payload, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['status'] == AdvertisementBooking.Status.PENDING
    assert data['quoted_price'] == '1500.00'
    assert data['currency'] == 'INR'
    assert data['whatsapp_url'].startswith('https://wa.me/919999988888?text=')
    booking = AdvertisementBooking.objects.get(id=data['id'])
    assert booking.area == area
    assert booking.quoted_price == Decimal('1500.00')


@pytest.mark.django_db
def test_local_booking_requires_area():
    response = APIClient().post(
        '/api/v1/ads/bookings/',
        {
            'advertiser_name': 'Ravi',
            'phone': '9876543210',
            'business_name': 'Ravi Mobiles',
            'ad_type': 'local',
            'duration_days': 7,
        },
        format='json',
    )

    assert response.status_code == 400
    assert 'area_id' in response.json()['errors']['details']


@pytest.mark.django_db
def test_guest_can_create_main_booking_without_area(settings):
    settings.ADS_WHATSAPP_PHONE = ''
    _pricing(ad_type='main', area=None, price='5000.00')
    payload = {
        'advertiser_name': 'Ravi',
        'phone': '9876543210',
        'business_name': 'Ravi Mobiles',
        'ad_type': 'main',
        'duration_days': 7,
        'message': '',
    }

    response = APIClient().post('/api/v1/ads/bookings/', payload, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['quoted_price'] == '5000.00'
    assert data['whatsapp_url'] == ''
    assert AdvertisementBooking.objects.get(id=data['id']).area is None


@pytest.mark.django_db
def test_guest_can_book_explicit_state_scope_and_ad_format():
    area = _area('Andhra Pradesh', state='Andhra Pradesh', district='', city='')
    _pricing(area=area, price='3000.00')

    response = APIClient().post(
        '/api/v1/ads/bookings/',
        {
            'advertiser_name': 'Ravi',
            'phone': '9876543210',
            'business_name': 'Ravi Mobiles',
            'scope': 'state',
            'ad_format': 'video',
            'area_id': str(area.id),
            'duration_days': 7,
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['scope'] == 'state'
    assert data['ad_format'] == 'video'
    assert data['ad_type'] == 'local'
    assert data['area']['id'] == str(area.id)


@pytest.mark.django_db
def test_legacy_local_payload_auto_classifies_state_area():
    area = _area('Andhra Pradesh', state='Andhra Pradesh', district='', city='')
    _pricing(area=area)

    response = APIClient().post(
        '/api/v1/ads/bookings/',
        {
            'advertiser_name': 'Ravi',
            'phone': '9876543210',
            'business_name': 'Ravi Mobiles',
            'ad_type': 'local',
            'area_id': str(area.id),
            'duration_days': 7,
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    assert response.json()['data']['scope'] == 'state'


@pytest.mark.django_db
def test_state_scope_rejects_district_area():
    area = _area('Guntur', state='Andhra Pradesh', district='Guntur', city='')
    _pricing(area=area)

    response = APIClient().post(
        '/api/v1/ads/bookings/',
        {
            'advertiser_name': 'Ravi',
            'phone': '9876543210',
            'business_name': 'Ravi Mobiles',
            'scope': 'state',
            'area_id': str(area.id),
            'duration_days': 7,
        },
        format='json',
    )

    assert response.status_code == 400
    assert response.json()['errors']['details']['area_id'][0] == 'Select a state-level advertisement area.'


@pytest.mark.django_db
def test_booking_rejects_invalid_pricing_selection():
    response = APIClient().post(
        '/api/v1/ads/bookings/',
        {
            'advertiser_name': 'Ravi',
            'phone': '9876543210',
            'business_name': 'Ravi Mobiles',
            'ad_type': 'main',
            'duration_days': 7,
        },
        format='json',
    )

    assert response.status_code == 404
    assert response.json()['errors']['message'] == 'Advertisement pricing not found.'


def test_ad_booking_models_registered_in_admin():
    assert AdvertisementArea in admin.site._registry
    assert AdvertisementPricing in admin.site._registry
    assert AdvertisementBooking in admin.site._registry


@pytest.mark.django_db
def test_admin_booking_actions_apply_validated_transitions(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='booking-action-admin@example.com', password='pass12345', is_admin=True,
    )
    booking = AdvertisementBooking.objects.create(
        advertiser_name='Advertiser', phone='9999999999', business_name='Business',
        ad_type=AdvertisementPricing.AdType.MAIN,
        duration_days=7, quoted_price=Decimal('1000.00'),
    )
    client = _client_for(admin_user)

    approved = client.post(
        f'/admin/api/ads/bookings/{booking.id}/approve/',
        {'notes': 'Payment verified.'},
        format='json',
    )
    assert approved.status_code == 200, approved.content
    booking.refresh_from_db()
    assert booking.status == AdvertisementBooking.Status.APPROVED
    assert booking.admin_notes == 'Payment verified.'

    invalid = client.post(f'/admin/api/ads/bookings/{booking.id}/reject/', {}, format='json')
    assert invalid.status_code == 400

    cancelled = client.post(
        f'/admin/api/ads/bookings/{booking.id}/cancel/',
        {'notes': 'Advertiser cancelled.'},
        format='json',
    )
    assert cancelled.status_code == 200, cancelled.content
    booking.refresh_from_db()
    assert booking.status == AdvertisementBooking.Status.CANCELLED


@pytest.mark.django_db
def test_existing_ad_list_still_works():
    AdBanner.objects.create(
        title='Feed Banner',
        image_url='https://cdn.varadhi.example.com/ads/banner.jpg',
        destination_url='https://example.com',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/')

    assert response.status_code == 200
    assert response.json()['data'][0]['image_url'] == 'https://cdn.varadhi.example.com/ads/banner.jpg'


@pytest.mark.django_db
def test_video_ad_list_returns_video_url():
    AdBanner.objects.create(
        title='Feed Video Ad',
        image_url='https://cdn.varadhi.example.com/ads/video-poster.jpg',
        video_url='https://cdn.varadhi.example.com/ads/video-ad.mp4',
        destination_url='https://example.com/video-ad',
        ad_type=AdBanner.AdType.VIDEO,
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/')

    assert response.status_code == 200
    data = response.json()['data'][0]
    assert data['ad_type'] == AdBanner.AdType.VIDEO
    assert data['image_url'] == 'https://cdn.varadhi.example.com/ads/video-poster.jpg'
    assert data['video_url'] == 'https://cdn.varadhi.example.com/ads/video-ad.mp4'


@pytest.mark.django_db
def test_existing_ad_event_still_works():
    ad = AdBanner.objects.create(
        title='Feed Banner',
        image_url='https://cdn.varadhi.example.com/ads/banner.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    cache.delete(f'ad:{ad.id}:impressions')

    response = APIClient().post('/api/v1/ads/event/', {'ad_id': str(ad.id), 'event_type': 'impression'}, format='json')

    assert response.status_code == 200
    assert response.json()['data']['recorded'] is True


@pytest.mark.django_db
def test_ad_event_duplicate_impression_does_not_increment_again():
    ad = AdBanner.objects.create(
        title='Feed Banner',
        image_url='https://cdn.varadhi.example.com/ads/banner.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    client = APIClient()
    payload = {'ad_id': str(ad.id), 'event_type': 'impression'}

    first = client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='device-a')
    second = client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='device-a')

    assert first.status_code == 200
    assert second.status_code == 200
    ad.refresh_from_db()
    assert ad.impression_count == 1
    assert second.json()['data']['recorded'] is False


@pytest.mark.django_db
def test_ad_event_different_ad_increments_separately():
    ad_a = AdBanner.objects.create(
        title='Feed Banner A',
        image_url='https://cdn.varadhi.example.com/ads/a.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    ad_b = AdBanner.objects.create(
        title='Feed Banner B',
        image_url='https://cdn.varadhi.example.com/ads/b.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    client = APIClient()

    client.post('/api/v1/ads/event/', {'ad_id': str(ad_a.id), 'event_type': 'impression'}, format='json', HTTP_X_DEVICE_ID='device-a')
    client.post('/api/v1/ads/event/', {'ad_id': str(ad_b.id), 'event_type': 'impression'}, format='json', HTTP_X_DEVICE_ID='device-a')

    ad_a.refresh_from_db()
    ad_b.refresh_from_db()
    assert ad_a.impression_count == 1
    assert ad_b.impression_count == 1


@pytest.mark.django_db
def test_ad_event_duplicate_click_does_not_increment_again():
    ad = AdBanner.objects.create(
        title='Feed Banner',
        image_url='https://cdn.varadhi.example.com/ads/banner.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    client = APIClient()
    payload = {'ad_id': str(ad.id), 'event_type': 'click'}

    client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='device-a')
    client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='device-a')

    ad.refresh_from_db()
    assert ad.click_count == 1


@pytest.mark.django_db
def test_location_ads_return_global_and_matching_area_only():
    suryapet = _area('Suryapet', district='Suryapet', city='')
    hyderabad = _area('Hyderabad', district='Hyderabad', city='')
    global_ad = AdBanner.objects.create(
        title='Global Banner',
        image_url='https://cdn.varadhi.example.com/ads/global.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.GLOBAL,
        is_active=True,
    )
    local_ad = AdBanner.objects.create(
        title='Suryapet Banner',
        image_url='https://cdn.varadhi.example.com/ads/suryapet.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=suryapet,
        is_active=True,
    )
    AdBanner.objects.create(
        title='Hyderabad Banner',
        image_url='https://cdn.varadhi.example.com/ads/hyd.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=hyderabad,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/', {'state': 'Telangana', 'district': 'Suryapet'})

    assert response.status_code == 200
    ids = {item['id'] for item in response.json()['data']}
    assert ids == {str(global_ad.id), str(local_ad.id)}


@pytest.mark.django_db
def test_state_campaign_reaches_district_and_village_users_in_same_state():
    state_area = _area(
        'Andhra Pradesh',
        state='Andhra Pradesh',
        district='',
        city='',
        subdistrict='',
        village='',
    )
    state_ad = AdBanner.objects.create(
        title='Andhra Pradesh Campaign',
        image_url='https://cdn.varadhi.example.com/ads/ap.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=state_area,
        is_active=True,
    )

    response = APIClient().get(
        '/api/v1/ads/',
        {
            'state': 'Andhra Pradesh',
            'district': 'Guntur',
            'subdistrict': 'Tenali',
            'village': 'Kollipara',
        },
    )
    other_state = APIClient().get('/api/v1/ads/', {'state': 'Telangana', 'district': 'Hyderabad'})

    assert response.status_code == 200
    assert [item['id'] for item in response.json()['data']] == [str(state_ad.id)]
    assert other_state.json()['data'] == []


@pytest.mark.django_db
def test_location_ads_trim_and_ignore_case_for_input_location():
    suryapet = _area('Suryapet', district='Suryapet', city='')
    local_ad = AdBanner.objects.create(
        title='Suryapet Banner',
        image_url='https://cdn.varadhi.example.com/ads/suryapet.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=suryapet,
        is_active=True,
    )
    hyderabad = _area('Hyderabad', district='Hyderabad', city='Hyderabad')
    AdBanner.objects.create(
        title='Hyderabad Banner',
        image_url='https://cdn.varadhi.example.com/ads/hyd.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=hyderabad,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/', {'state': ' TELANGANA ', 'district': 'suryapet'})

    assert response.status_code == 200
    assert [item['id'] for item in response.json()['data']] == [str(local_ad.id)]


@pytest.mark.django_db
@pytest.mark.parametrize('district', ['Hyderabad', 'Kodad'])
def test_suryapet_ad_hidden_for_other_locations(district):
    suryapet = _area('Suryapet', district='Suryapet', city='Suryapet')
    global_ad = AdBanner.objects.create(
        title='Global Banner',
        image_url='https://cdn.varadhi.example.com/ads/global.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.GLOBAL,
        is_active=True,
    )
    AdBanner.objects.create(
        title='Suryapet Banner',
        image_url='https://cdn.varadhi.example.com/ads/suryapet.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=suryapet,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/', {'state': 'Telangana', 'district': district})

    assert response.status_code == 200
    assert [item['id'] for item in response.json()['data']] == [str(global_ad.id)]


@pytest.mark.django_db
def test_no_location_returns_only_global_ads():
    area = _area('Suryapet', district='Suryapet', city='Suryapet')
    global_ad = AdBanner.objects.create(
        title='Global Banner',
        image_url='https://cdn.varadhi.example.com/ads/global.jpg',
        target_scope=AdBanner.TargetScope.GLOBAL,
        is_active=True,
    )
    AdBanner.objects.create(
        title='Local Banner',
        image_url='https://cdn.varadhi.example.com/ads/local.jpg',
        target_scope=AdBanner.TargetScope.AREA,
        area=area,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/')

    assert response.status_code == 200
    assert [item['id'] for item in response.json()['data']] == [str(global_ad.id)]


@pytest.mark.django_db
def test_ad_cache_separates_locations():
    suryapet = _area('Suryapet', district='Suryapet', city='')
    AdBanner.objects.create(
        title='Suryapet Banner',
        image_url='https://cdn.varadhi.example.com/ads/suryapet.jpg',
        target_scope=AdBanner.TargetScope.AREA,
        area=suryapet,
        is_active=True,
    )
    client = APIClient()

    suryapet_response = client.get('/api/v1/ads/', {'state': 'Telangana', 'district': 'Suryapet'})
    hyd_response = client.get('/api/v1/ads/', {'state': 'Telangana', 'district': 'Hyderabad'})

    assert [item['image_url'] for item in suryapet_response.json()['data']] == ['https://cdn.varadhi.example.com/ads/suryapet.jpg']
    assert hyd_response.json()['data'] == []


@pytest.mark.django_db
def test_admin_can_create_video_ad(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='ads-video-admin@example.com',
        password='pass12345',
        full_name='Ads Video Admin',
        is_admin=True,
    )
    client = _client_for(admin_user)

    response = client.post(
        '/api/v1/ads/admin/',
        {
            'title': 'Video Campaign',
            'image_url': 'https://cdn.varadhi.example.com/ads/video-poster.jpg',
            'video_url': 'https://cdn.varadhi.example.com/ads/video-campaign.mp4',
            'ad_type': AdBanner.AdType.VIDEO,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.GLOBAL,
            'is_active': True,
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['ad_type'] == AdBanner.AdType.VIDEO
    assert data['video_url'] == 'https://cdn.varadhi.example.com/ads/video-campaign.mp4'
    assert AdBanner.objects.filter(ad_type=AdBanner.AdType.VIDEO, video_url__endswith='video-campaign.mp4').exists()


@pytest.mark.django_db
def test_admin_can_create_video_ad_with_upload(django_user_model, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    admin_user = django_user_model.objects.create_user(
        email='ads-video-upload-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    client = _client_for(admin_user)

    response = client.post(
        '/api/v1/ads/admin/',
        {
            'title': 'Uploaded Video Campaign',
            'image_url': 'https://cdn.varadhi.example.com/ads/uploaded-video-poster.jpg',
            'video_upload': _mp4_upload(),
            'ad_type': AdBanner.AdType.VIDEO,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.GLOBAL,
            'is_active': True,
        },
        format='multipart',
    )

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['ad_type'] == AdBanner.AdType.VIDEO
    assert '/ads/videos/' in data['video_url']
    ad = AdBanner.objects.get(id=data['id'])
    assert ad.video_file.name.startswith('ads/videos/')

    public_response = APIClient().get('/api/v1/ads/')
    assert public_response.status_code == 200
    assert public_response.json()['data'][0]['video_url'] == data['video_url']


@pytest.mark.django_db
def test_admin_moving_ad_invalidates_old_and_new_zone_caches(django_user_model, monkeypatch):
    admin_user = django_user_model.objects.create_user(
        email='ads-zone-cache-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    ad = AdBanner.objects.create(
        title='Move cached video campaign',
        ad_type=AdBanner.AdType.VIDEO,
        placement_zone=AdBanner.PlacementZone.FEED,
        video_url='https://cdn.varadhi.example.com/ads/video-campaign.mp4',
    )
    invalidated_zones = []
    monkeypatch.setattr(
        'apps.ads.views.AdService.invalidate_ad_cache',
        invalidated_zones.append,
    )

    response = _client_for(admin_user).patch(
        f'/api/v1/ads/admin/{ad.id}/',
        {'placement_zone': AdBanner.PlacementZone.SPLASH},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert invalidated_zones == [
        AdBanner.PlacementZone.FEED,
        AdBanner.PlacementZone.SPLASH,
    ]


@pytest.mark.django_db
def test_admin_video_ad_requires_video_url(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='ads-video-missing@example.com',
        password='pass12345',
        is_admin=True,
    )
    client = _client_for(admin_user)

    response = client.post(
        '/api/v1/ads/admin/',
        {
            'title': 'Broken Video Campaign',
            'image_url': 'https://cdn.varadhi.example.com/ads/video-poster.jpg',
            'ad_type': AdBanner.AdType.VIDEO,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.GLOBAL,
            'is_active': True,
        },
        format='json',
    )

    assert response.status_code == 400
    assert 'video_url' in response.json()['errors']['details']


def test_admin_can_create_global_and_area_ads(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='ads-admin@example.com',
        password='pass12345',
        full_name='Ads Admin',
        is_admin=True,
    )
    area = _area('Suryapet', district='Suryapet', city='Suryapet')
    client = _client_for(admin_user)

    global_response = client.post(
        '/api/v1/ads/admin/',
        {
            'title': 'Global Admin Ad',
            'image_url': 'https://cdn.varadhi.example.com/ads/global-admin.jpg',
            'ad_type': AdBanner.AdType.BANNER,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.GLOBAL,
            'is_active': True,
        },
        format='json',
    )
    area_response = client.post(
        '/api/v1/ads/admin/',
        {
            'title': 'Area Admin Ad',
            'image_url': 'https://cdn.varadhi.example.com/ads/area-admin.jpg',
            'ad_type': AdBanner.AdType.NATIVE,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.AREA,
            'area_id': str(area.id),
            'is_active': True,
        },
        format='json',
    )

    assert global_response.status_code == 201, global_response.content
    assert area_response.status_code == 201, area_response.content
    assert AdBanner.objects.filter(target_scope=AdBanner.TargetScope.GLOBAL).exists()
    assert AdBanner.objects.filter(target_scope=AdBanner.TargetScope.AREA, area=area).exists()


@pytest.mark.django_db
@pytest.mark.parametrize('ad_type', [AdBanner.AdType.BOX, AdBanner.AdType.THREE_D])
def test_admin_can_create_new_visual_ad_formats(django_user_model, ad_type):
    admin_user = django_user_model.objects.create_user(
        email=f'ads-{ad_type}-admin@example.com',
        password='pass12345',
        full_name='Ads Format Admin',
        is_admin=True,
    )

    response = _client_for(admin_user).post(
        '/api/v1/ads/admin/',
        {
            'title': f'{ad_type} Campaign',
            'image_url': f'https://cdn.varadhi.example.com/ads/{ad_type}.jpg',
            'ad_type': ad_type,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.GLOBAL,
            'display_frequency': 4,
            'display_duration_seconds': 6,
            'daily_max_impressions_per_user': 5,
            'is_active': True,
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['ad_type'] == ad_type
    assert data['display_frequency'] == 4
    assert data['display_duration_seconds'] == 6
    assert data['daily_max_impressions_per_user'] == 5


@pytest.mark.django_db
def test_non_admin_cannot_create_ads(django_user_model):
    user = django_user_model.objects.create_user(email='ads-user@example.com', password='pass12345')

    response = _client_for(user).post(
        '/api/v1/ads/admin/',
        {
            'title': 'Blocked',
            'image_url': 'https://cdn.varadhi.example.com/ads/blocked.jpg',
        },
        format='json',
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_ad_decision_engine_prefers_matching_local_ad_over_global():
    area = _area('Madhapur', state='Telangana', district='Hyderabad', city='Hyderabad', village='Madhapur')
    global_ad = AdBanner.objects.create(
        title='Global Campaign',
        image_url='https://cdn.varadhi.example.com/ads/global.jpg',
        target_scope=AdBanner.TargetScope.GLOBAL,
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    local_ad = AdBanner.objects.create(
        title='Madhapur Campaign',
        image_url='https://cdn.varadhi.example.com/ads/madhapur.jpg',
        target_scope=AdBanner.TargetScope.AREA,
        area=area,
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/', {'state': 'Telangana', 'district': 'Hyderabad', 'village': 'Madhapur'})

    assert response.status_code == 200
    ids = [item['id'] for item in response.json()['data']]
    assert ids[0] == str(local_ad.id)
    assert str(global_ad.id) in ids


@pytest.mark.django_db
def test_ad_decision_engine_respects_frequency_cap(settings):
    settings.ADS_FREQUENCY_HOURLY_CAP = 1
    ad = AdBanner.objects.create(
        title='Frequency Campaign',
        image_url='https://cdn.varadhi.example.com/ads/frequency.jpg',
        target_scope=AdBanner.TargetScope.GLOBAL,
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    client = APIClient()

    first_list = client.get('/api/v1/ads/', HTTP_X_DEVICE_ID='device-frequency')
    impression = client.post('/api/v1/ads/event/', {'ad_id': str(ad.id), 'event_type': 'impression'}, format='json', HTTP_X_DEVICE_ID='device-frequency')
    second_list = client.get('/api/v1/ads/', HTTP_X_DEVICE_ID='device-frequency')

    assert first_list.status_code == 200
    assert impression.status_code == 200
    assert second_list.status_code == 200
    assert [item['id'] for item in first_list.json()['data']] == [str(ad.id)]
    assert second_list.json()['data'] == []


@pytest.mark.django_db
def test_ad_decision_engine_respects_per_ad_daily_cap(settings):
    settings.ADS_FREQUENCY_HOURLY_CAP = 0
    settings.ADS_FREQUENCY_DAILY_CAP = 20
    ad = AdBanner.objects.create(
        title='Daily Cap Campaign',
        image_url='https://cdn.varadhi.example.com/ads/daily-cap.jpg',
        target_scope=AdBanner.TargetScope.GLOBAL,
        placement_zone=AdBanner.PlacementZone.FEED,
        daily_max_impressions_per_user=1,
        is_active=True,
    )
    client = APIClient()

    first_list = client.get('/api/v1/ads/', HTTP_X_DEVICE_ID='device-daily-cap')
    impression = client.post('/api/v1/ads/event/', {'ad_id': str(ad.id), 'event_type': 'impression'}, format='json', HTTP_X_DEVICE_ID='device-daily-cap')
    second_list = client.get('/api/v1/ads/', HTTP_X_DEVICE_ID='device-daily-cap')

    assert first_list.status_code == 200
    assert impression.status_code == 200
    assert second_list.status_code == 200
    assert [item['id'] for item in first_list.json()['data']] == [str(ad.id)]
    assert second_list.json()['data'] == []


@pytest.mark.django_db
def test_ads_can_have_independent_frequency_by_type():
    banner = AdBanner.objects.create(
        title='Banner Every Four',
        image_url='https://cdn.varadhi.example.com/ads/banner-four.jpg',
        ad_type=AdBanner.AdType.BANNER,
        placement_zone=AdBanner.PlacementZone.FEED,
        display_frequency=4,
        display_duration_seconds=0,
        is_active=True,
    )
    video = AdBanner.objects.create(
        title='Video Every Ten',
        image_url='https://cdn.varadhi.example.com/ads/video-poster.jpg',
        video_url='https://cdn.varadhi.example.com/ads/video-ten.mp4',
        ad_type=AdBanner.AdType.VIDEO,
        placement_zone=AdBanner.PlacementZone.FEED,
        display_frequency=10,
        display_duration_seconds=5,
        is_active=True,
    )

    response = APIClient().get('/api/v1/ads/')

    assert response.status_code == 200
    by_id = {item['id']: item for item in response.json()['data']}
    assert by_id[str(banner.id)]['display_frequency'] == 4
    assert by_id[str(banner.id)]['display_duration_seconds'] == 0
    assert by_id[str(video.id)]['display_frequency'] == 10
    assert by_id[str(video.id)]['display_duration_seconds'] == 5


@pytest.mark.django_db
def test_ad_decision_returns_ad_only_when_content_index_matches_frequency():
    ad = AdBanner.objects.create(
        title='Every Four Articles',
        image_url='https://cdn.varadhi.example.com/ads/every-four.jpg',
        ad_type=AdBanner.AdType.BANNER,
        placement_zone=AdBanner.PlacementZone.FEED,
        display_frequency=4,
        is_active=True,
    )
    client = APIClient()

    before_slot = client.post(
        '/api/v1/ads/decision/',
        {'placement_zone': 'feed', 'content_index': 3, 'slot': 'home_feed_inline'},
        format='json',
        HTTP_X_DEVICE_ID='decision-device',
    )
    matching_slot = client.post(
        '/api/v1/ads/decision/',
        {'placement_zone': 'feed', 'content_index': 4, 'slot': 'home_feed_inline'},
        format='json',
        HTTP_X_DEVICE_ID='decision-device',
    )

    assert before_slot.status_code == 200
    assert before_slot.json()['data']['should_show'] is False
    assert before_slot.json()['data']['reason'] == 'frequency_not_due'
    assert matching_slot.status_code == 200
    assert matching_slot.json()['data']['should_show'] is True
    assert [item['id'] for item in matching_slot.json()['data']['ads']] == [str(ad.id)]
    assert cache.get(f'ad:{ad.id}:impressions') is None


@pytest.mark.django_db
@pytest.mark.parametrize('placement_zone', [
    AdBanner.PlacementZone.HOME_TOP,
    AdBanner.PlacementZone.CATEGORY,
    AdBanner.PlacementZone.UGC_FEED,
    AdBanner.PlacementZone.VIDEO_FEED,
    AdBanner.PlacementZone.ARTICLE_END,
])
def test_new_placement_zones_are_available_from_public_ad_list(placement_zone):
    ad = AdBanner.objects.create(
        title=f'{placement_zone} campaign',
        image_url='https://cdn.varadhi.example.com/ads/new-placement.jpg',
        placement_zone=placement_zone,
        is_active=True,
    )

    by_placement_zone = APIClient().get(
        '/api/v1/ads/',
        {'placement_zone': placement_zone},
        HTTP_X_DEVICE_ID=f'{placement_zone}-placement-device',
    )
    by_zone_alias = APIClient().get(
        '/api/v1/ads/',
        {'zone': placement_zone},
        HTTP_X_DEVICE_ID=f'{placement_zone}-alias-device',
    )

    assert by_placement_zone.status_code == 200
    assert [item['id'] for item in by_placement_zone.json()['data']] == [str(ad.id)]
    assert by_zone_alias.status_code == 200
    assert [item['id'] for item in by_zone_alias.json()['data']] == [str(ad.id)]


@pytest.mark.django_db
@pytest.mark.parametrize('placement_zone', [
    AdBanner.PlacementZone.CATEGORY,
    AdBanner.PlacementZone.UGC_FEED,
    AdBanner.PlacementZone.VIDEO_FEED,
])
def test_new_feed_placement_decisions_require_matching_content_index(placement_zone):
    ad = AdBanner.objects.create(
        title=f'{placement_zone} every six items',
        image_url='https://cdn.varadhi.example.com/ads/feed-placement.jpg',
        placement_zone=placement_zone,
        display_frequency=6,
        is_active=True,
    )
    client = APIClient()

    before_slot = client.post(
        '/api/v1/ads/decision/',
        {'placement_zone': placement_zone, 'content_index': 5},
        format='json',
        HTTP_X_DEVICE_ID=f'{placement_zone}-before-device',
    )
    matching_slot = client.post(
        '/api/v1/ads/decision/',
        {'zone': placement_zone, 'content_index': 6},
        format='json',
        HTTP_X_DEVICE_ID=f'{placement_zone}-matching-device',
    )

    assert before_slot.status_code == 200
    assert before_slot.json()['data']['should_show'] is False
    assert before_slot.json()['data']['reason'] == 'frequency_not_due'
    assert before_slot.json()['data']['frequency']['content_index_required'] is True
    assert matching_slot.status_code == 200
    assert matching_slot.json()['data']['should_show'] is True
    assert [item['id'] for item in matching_slot.json()['data']['ads']] == [str(ad.id)]


@pytest.mark.django_db
@pytest.mark.parametrize('placement_zone', [
    AdBanner.PlacementZone.HOME_TOP,
    AdBanner.PlacementZone.ARTICLE_END,
])
def test_new_single_slot_placement_decisions_do_not_require_content_index(placement_zone):
    ad = AdBanner.objects.create(
        title=f'{placement_zone} single slot',
        image_url='https://cdn.varadhi.example.com/ads/single-placement.jpg',
        placement_zone=placement_zone,
        display_frequency=5,
        is_active=True,
    )

    response = APIClient().post(
        '/api/v1/ads/decision/',
        {'placement_zone': placement_zone},
        format='json',
        HTTP_X_DEVICE_ID=f'{placement_zone}-device',
    )

    assert response.status_code == 200
    assert response.json()['data']['should_show'] is True
    assert response.json()['data']['frequency']['content_index_required'] is False
    assert [item['id'] for item in response.json()['data']['ads']] == [str(ad.id)]


@pytest.mark.django_db
def test_ad_decision_respects_location_targeting():
    suryapet = _area('Suryapet', district='Suryapet', city='')
    hyderabad = _area('Hyderabad', district='Hyderabad', city='')
    local_ad = AdBanner.objects.create(
        title='Suryapet Box',
        image_url='https://cdn.varadhi.example.com/ads/suryapet-box.jpg',
        ad_type=AdBanner.AdType.BOX,
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=suryapet,
        display_frequency=1,
        is_active=True,
    )
    AdBanner.objects.create(
        title='Hyderabad Box',
        image_url='https://cdn.varadhi.example.com/ads/hyd-box.jpg',
        ad_type=AdBanner.AdType.BOX,
        placement_zone=AdBanner.PlacementZone.FEED,
        target_scope=AdBanner.TargetScope.AREA,
        area=hyderabad,
        display_frequency=1,
        is_active=True,
    )

    response = APIClient().post(
        '/api/v1/ads/decision/',
        {
            'placement_zone': 'feed',
            'content_index': 1,
            'ad_type': 'box',
            'state': 'Telangana',
            'district': 'Suryapet',
        },
        format='json',
        HTTP_X_DEVICE_ID='decision-location',
    )

    assert response.status_code == 200
    data = response.json()['data']
    assert data['should_show'] is True
    assert [item['id'] for item in data['ads']] == [str(local_ad.id)]


@pytest.mark.django_db
def test_ad_decision_respects_daily_cap_after_recorded_impression(settings):
    settings.ADS_FREQUENCY_HOURLY_CAP = 0
    settings.ADS_FREQUENCY_DAILY_CAP = 20
    ad = AdBanner.objects.create(
        title='Daily Cap Decision',
        image_url='https://cdn.varadhi.example.com/ads/decision-cap.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        daily_max_impressions_per_user=1,
        display_frequency=1,
        is_active=True,
    )
    client = APIClient()

    first_decision = client.post(
        '/api/v1/ads/decision/',
        {'placement_zone': 'feed', 'content_index': 1},
        format='json',
        HTTP_X_DEVICE_ID='decision-cap-device',
    )
    event = client.post(
        '/api/v1/ads/event/',
        {'ad_id': str(ad.id), 'event_type': 'impression'},
        format='json',
        HTTP_X_DEVICE_ID='decision-cap-device',
    )
    second_decision = client.post(
        '/api/v1/ads/decision/',
        {'placement_zone': 'feed', 'content_index': 2},
        format='json',
        HTTP_X_DEVICE_ID='decision-cap-device',
    )

    assert first_decision.status_code == 200
    assert first_decision.json()['data']['should_show'] is True
    assert event.status_code == 200
    assert second_decision.status_code == 200
    assert second_decision.json()['data']['should_show'] is False
    assert second_decision.json()['data']['reason'] == 'no_eligible_ads'


@pytest.mark.django_db
def test_ad_event_accepts_enterprise_event_types_and_enqueues_analytics(monkeypatch, django_capture_on_commit_callbacks):
    ad = AdBanner.objects.create(
        title='Viewability Campaign',
        image_url='https://cdn.varadhi.example.com/ads/viewability.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
    )
    calls = []

    def fake_enqueue(*, data, user=None):
        calls.append(data)

    monkeypatch.setattr('apps.analytics.services.AnalyticsEventService.enqueue_event', fake_enqueue)

    with django_capture_on_commit_callbacks(execute=True):
        response = APIClient().post('/api/v1/ads/event/', {'ad_id': str(ad.id), 'event_type': 'viewability'}, format='json', HTTP_X_DEVICE_ID='device-view')

    assert response.status_code == 200
    assert response.json()['data']['recorded'] is True
    assert calls[0]['event_type'] == 'ad_viewability'
    assert calls[0]['metadata']['ad_id'] == str(ad.id)


@pytest.mark.django_db
def test_admin_ad_intelligence_endpoint_is_admin_only(django_user_model):
    admin_user = django_user_model.objects.create_user(email='ads-intel-admin@example.com', password='pass12345', is_admin=True)
    regular_user = django_user_model.objects.create_user(email='ads-intel-user@example.com', password='pass12345')
    AdBanner.objects.create(
        title='Health Campaign',
        image_url='https://cdn.varadhi.example.com/ads/health.jpg',
        placement_zone=AdBanner.PlacementZone.FEED,
        is_active=True,
        impression_count=100,
        click_count=5,
    )

    anon = APIClient().get('/api/v1/ads/admin/intelligence/')
    forbidden = _client_for(regular_user).get('/api/v1/ads/admin/intelligence/')
    allowed = _client_for(admin_user).get('/api/v1/ads/admin/intelligence/')

    assert anon.status_code in {401, 403}
    assert forbidden.status_code == 403
    assert allowed.status_code == 200, allowed.content
    data = allowed.json()['data']
    assert data['active_ads'] == 1
    assert data['running_ads'] == 1
    assert data['ctr'] == 5.0
    assert data['top_campaigns'][0]['title'] == 'Health Campaign'


@pytest.mark.django_db
def test_admin_ad_list_and_detail_include_pending_redis_metrics(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='ads-live-metrics-admin@example.com',
        password='pass12345',
        full_name='Ads Live Metrics Admin',
        is_admin=True,
    )
    ad = AdBanner.objects.create(
        title='Live Metrics Campaign',
        image_url='https://cdn.varadhi.example.com/ads/live-metrics.jpg',
        impression_count=100,
        click_count=4,
    )
    cache.set(f'ad:{ad.id}:impressions', 25)
    cache.set(f'ad:{ad.id}:clicks', 6)
    client = _client_for(admin_user)

    list_response = client.get('/admin/api/ads/')
    detail_response = client.get(f'/admin/api/ads/{ad.id}/')

    assert list_response.status_code == 200, list_response.content
    assert detail_response.status_code == 200, detail_response.content
    list_item = next(item for item in list_response.json()['data'] if item['id'] == str(ad.id))
    detail = detail_response.json()['data']
    for payload in (list_item, detail):
        assert payload['impression_count'] == 125
        assert payload['click_count'] == 10
        assert payload['ctr'] == 8.0

    ad.refresh_from_db()
    assert ad.impression_count == 100
    assert ad.click_count == 4
    cache.delete(f'ad:{ad.id}:impressions')
    cache.delete(f'ad:{ad.id}:clicks')

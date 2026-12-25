from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.contrib import admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError

from apps.ads.admin import AdBannerAdmin
from apps.ads.commercial import VariantSerializer
from apps.ads.models import AdBanner, AdCampaign, AdCreativeFace, AdCreativeVariant, AdDeliveryEvent, AdExposure, Advertiser
from apps.ads.serializers import AdBannerAdminSerializer
from apps.ads.tracking import creative_revision, issue_exposures

pytestmark = pytest.mark.django_db
BASE = '/admin/api/ads/'
FACES = ('front', 'right', 'back', 'left')


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()


@pytest.fixture
def operator(admin_user):
    client = APIClient()
    client.force_authenticate(admin_user)
    return client


@pytest.fixture
def cube(operator):
    response = operator.post(BASE, {
        'title': 'Four-face fixture', 'ad_type': 'three_d', 'presentation_mode': 'four_faces',
        'image_url': 'https://example.com/fallback.jpg', 'is_active': False, 'display_frequency': 1,
        'destination_url': 'https://example.com/shop',
    }, format='json')
    assert response.status_code == 201, response.content
    pk = response.json()['data']['id']
    for face in FACES:
        response = operator.patch(f'{BASE}{pk}/faces/{face}/', {'image_url': f'https://example.com/{face}.jpg'}, format='json')
        assert response.status_code == 200, response.content
    assert operator.patch(f'{BASE}{pk}/', {'is_active': True}, format='json').status_code == 200
    return AdBanner.objects.get(pk=pk)


def decision(**changes):
    payload = {'placement_zone': 'feed', 'tracking_version': 2, 'supported_ad_types': ['three_d'],
               'supports_four_face_3d': True, 'content_index': 1, **changes}
    return APIClient().post('/api/v1/ads/decision/', payload, format='json', HTTP_X_DEVICE_ID='four-face-phone')


def image_upload():
    buffer = BytesIO()
    Image.new('RGB', (32, 32), 'red').save(buffer, 'PNG')
    return SimpleUploadedFile('face.png', buffer.getvalue(), content_type='image/png')


def test_explicit_capability_and_legacy_response_unchanged(cube):
    for version in (1, 2):
        response = decision(tracking_version=version, supports_four_face_3d=False)
        assert response.status_code == 200
        assert response.json()['data']['ads'] == []
        response = APIClient().get('/api/v1/ads/', {'tracking_version': version}, HTTP_X_DEVICE_ID='four-face-phone')
        assert response.json()['data'] == []
    assert not AdExposure.objects.exists()
    response = decision()
    row = response.json()['data']['ads'][0]
    assert row['presentation_mode'] == 'four_faces'
    assert set(row['faces']) == set(FACES)
    assert row['image_url'] == cube.image_url
    assert row['tracking']['creative']['faces'] == row['faces']
    assert not AdDeliveryEvent.objects.exists()
    assert decision(tracking_version=1).status_code == 400
    legacy = AdBanner.objects.create(title='Existing', image_url='https://example.com/old.jpg')
    cache.clear()
    data = APIClient().get('/api/v1/ads/').json()['data'][0]
    assert data['id'] == str(legacy.pk)
    assert 'faces' not in data and 'presentation_mode' not in data


@pytest.mark.parametrize('values', [
    {'ad_type': 'banner', 'is_active': False},
    {'ad_type': 'three_d', 'is_active': True},
])
def test_invalid_mode_or_incomplete_active_create_rejected(operator, values):
    response = operator.post(BASE, {'title': 'Invalid', 'presentation_mode': 'four_faces',
        'image_url': 'https://example.com/a.jpg', **values}, format='json')
    assert response.status_code == 400
    assert not AdBanner.objects.exists()


def test_draft_incomplete_cannot_activate_or_serve(operator):
    ad = AdBanner.objects.create(title='Draft', ad_type='three_d', presentation_mode='four_faces', is_active=False,
                                 image_url='https://example.com/a.jpg')
    response = operator.patch(f'{BASE}{ad.pk}/', {'is_active': True}, format='json')
    assert response.status_code == 400
    # Corrupt direct-ORM enabling must still fail closed during selection.
    AdBanner.objects.filter(pk=ad.pk).update(is_active=True)
    assert decision().json()['data']['ads'] == []


def test_django_admin_bulk_enable_keeps_incomplete_draft_disabled():
    ad = AdBanner.objects.create(title='Incomplete', ad_type='three_d', presentation_mode='four_faces',
                                 image_url='https://example.com/a.jpg', is_active=False)
    model_admin = AdBannerAdmin(AdBanner, admin.site)
    with patch.object(model_admin, 'message_user'):
        model_admin.activate_ads(None, AdBanner.objects.filter(pk=ad.pk))
    ad.refresh_from_db()
    assert ad.is_active is False


def test_metadata_patch_keeps_faces_and_uploaded_replacement_switches_source(cube, operator):
    before = dict(cube.faces.values_list('face', 'image_url'))
    assert operator.patch(f'{BASE}{cube.pk}/', {'title': 'Rename'}, format='json').status_code == 200
    assert dict(cube.faces.values_list('face', 'image_url')) == before
    response = operator.patch(f'/api/v1/ads/admin/{cube.pk}/faces/front/', {'image_upload': image_upload()}, format='multipart')
    assert response.status_code == 200, response.content
    face = cube.faces.get(face='front')
    assert face.image and not face.image_url
    untouched = cube.faces.get(face='left').image_url
    assert operator.patch(f'{BASE}{cube.pk}/faces/front/', {'image_url': 'https://example.com/new.jpg'}, format='json').status_code == 200
    face.refresh_from_db()
    assert not face.image and face.image_url == 'https://example.com/new.jpg'
    assert cube.faces.get(face='left').image_url == untouched


@pytest.mark.parametrize('payload', [{}, {'image_url': ''}, {'image_url': 'ftp://example.com/a.jpg'},
                                      {'image_url': 'https://example.com/a.jpg', 'image_upload': 'bad'}])
def test_bad_face_payload_keeps_existing(cube, operator, payload):
    before = creative_revision(cube)
    assert operator.patch(f'{BASE}{cube.pk}/faces/front/', payload, format='json').status_code == 400
    assert creative_revision(cube) == before


def test_bad_upload_and_size_limit(cube, operator, settings):
    path = f'{BASE}{cube.pk}/faces/front/'
    assert operator.patch(path, {'image_upload': SimpleUploadedFile('bad.jpg', b'not-image', content_type='image/jpeg')}, format='multipart').status_code == 400
    settings.MAX_IMAGE_MB = 0
    assert operator.patch(path, {'image_upload': image_upload()}, format='multipart').status_code == 400


def test_face_permissions_and_unknown_face(cube, operator):
    path = f'{BASE}{cube.pk}/faces/front/'
    assert APIClient().patch(path, {'image_url': 'https://example.com/no.jpg'}, format='json').status_code in (401, 403)
    assert operator.patch(f'{BASE}{cube.pk}/faces/top/', {'image_url': 'https://example.com/no.jpg'}, format='json').status_code == 404
    assert operator.delete(path).status_code == 405


def test_unique_face_and_one_source_constraints(cube):
    with pytest.raises(IntegrityError), transaction.atomic():
        AdCreativeFace.objects.create(ad=cube, face='front', image_url='https://example.com/a.jpg')
    with pytest.raises(IntegrityError), transaction.atomic():
        AdCreativeFace.objects.filter(ad=cube, face='front').update(image_url='', image='')


def test_face_edit_invalidates_old_offer_and_render_count_is_per_exposure(cube, operator):
    row = decision().json()['data']['ads'][0]
    payload = {'ad_id': str(cube.pk), 'exposure_id': row['tracking']['exposure_id'], 'tracking_version': 2,
               'event_type': 'impression', 'placement_zone': 'feed'}
    client = APIClient()
    def send(values):
        return client.post('/api/v1/ads/event/', values, format='json', HTTP_X_DEVICE_ID='four-face-phone')
    assert send(payload).json()['data']['recorded'] is True
    assert send(payload).json()['data']['recorded'] is False
    assert send({**payload, 'event_type': 'viewability', 'visible_fraction': .5, 'visible_duration_ms': 1000}).status_code == 200
    assert send({**payload, 'event_type': 'click'}).status_code == 200
    cube.refresh_from_db()
    assert cube.impression_count == cube.verified_impression_count == cube.click_count == 1
    assert operator.patch(f'{BASE}{cube.pk}/faces/right/', {'image_url': 'https://example.com/changed.jpg'}, format='json').status_code == 200
    assert send(payload).status_code == 400
    assert 'Creative changed' in str(send(payload).json())
    assert not issue_exposures([cube], 'actor')


def test_recheck_presentation_after_selection(cube):
    def changed(rows, actor, **kwargs):
        AdBanner.objects.filter(pk=cube.pk).update(presentation_mode='four_faces')
        return issue_exposures(rows, actor, **kwargs)
    AdBanner.objects.filter(pk=cube.pk).update(presentation_mode='single_image')
    with patch('apps.ads.tracking.issue_exposures', side_effect=changed):
        assert decision(supports_four_face_3d=False).json()['data']['ads'] == []
    assert not AdExposure.objects.exists()


def test_variants_blocked_both_directions(cube, operator):
    response = operator.post(f'{BASE}variants/', {'ad': str(cube.pk), 'name': 'No variant'}, format='json')
    assert response.status_code == 400
    old = AdBanner.objects.create(title='Variant parent', ad_type='three_d', image_url='https://example.com/a.jpg')
    AdCreativeVariant.objects.create(ad=old, name='Existing')
    response = operator.patch(f'{BASE}{old.pk}/', {'presentation_mode': 'four_faces', 'is_active': False}, format='json')
    assert response.status_code == 400
    # Defense in depth for writes outside supported APIs.
    AdCreativeVariant.objects.create(ad=cube, name='Bypass')
    assert decision().json()['data']['ads'] == []
    assert not issue_exposures([cube], 'actor', supports_four_face_3d=True)


def test_variant_revalidates_parent_after_initial_validation(cube):
    AdBanner.objects.filter(pk=cube.pk).update(presentation_mode='single_image')
    serializer = VariantSerializer(data={'ad': str(cube.pk), 'name': 'Racing draft'})
    assert serializer.is_valid(), serializer.errors
    AdBanner.objects.filter(pk=cube.pk).update(presentation_mode='four_faces')
    with pytest.raises(ValidationError):
        serializer.save()
    assert not cube.variants.exists()


def test_legacy_variant_metadata_edit_with_archived_parent(operator):
    ad = AdBanner.objects.create(title='Historical', image_url='https://example.com/a.jpg', deleted_at=timezone.now())
    variant = AdCreativeVariant.objects.create(ad=ad, name='Existing draft')
    response = operator.patch(f'{BASE}variants/{variant.pk}/', {'name': 'Renamed draft'}, format='json')
    assert response.status_code == 200, response.content
    variant.refresh_from_db()
    assert variant.name == 'Renamed draft'


def test_campaign_capacity_and_accounting_unchanged(cube):
    campaign = AdCampaign.objects.create(advertiser=Advertiser.objects.create(name='Isolated'), name='Shared',
        status='active', approved_at=timezone.now(), start_date=timezone.now()-timedelta(days=1),
        end_date=timezone.now()+timedelta(days=1), require_payment=False, pacing='asap', impression_goal=1)
    cube.campaign = campaign
    cube.save()
    assert decision(supports_four_face_3d=False).json()['data']['ads'] == []
    assert not campaign.exposures.exists()
    row = decision().json()['data']['ads'][0]
    assert decision().json()['data']['ads'] == []
    campaign.refresh_from_db()
    assert campaign.delivered_impressions == 0
    assert not campaign.invoices.exists()
    assert not AdDeliveryEvent.objects.exists()
    payload = {'ad_id': str(cube.pk), 'exposure_id': row['tracking']['exposure_id'],
               'tracking_version': 2, 'event_type': 'impression'}
    client = APIClient()
    for recorded in (True, False):
        response = client.post('/api/v1/ads/event/', payload, format='json', HTTP_X_DEVICE_ID='four-face-phone')
        assert response.json()['data']['recorded'] is recorded
    campaign.refresh_from_db()
    assert campaign.delivered_impressions == campaign.daily_delivery.get().impressions == 1
    assert not campaign.invoices.exists()


def test_unsaved_legacy_admin_serializer_remains_usable():
    ad = AdBanner(title='Unsaved')
    assert AdBannerAdminSerializer(ad, context={'ad_metrics': {}}).data['faces'] == {}

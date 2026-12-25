import uuid
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ads.models import AdBanner
from apps.feedback.models import Feedback

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def feedback_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def reader(django_user_model):
    return django_user_model.objects.create_user(email='feedback-reader@example.com', password='test-pass')


@pytest.fixture
def admin_client(django_user_model):
    user = django_user_model.objects.create_user(email='feedback-admin@example.com', password='test-pass',
                                                is_admin=True, is_staff=True)
    client = APIClient()
    client.force_authenticate(user)
    return client


def payload(**overrides):
    return {'type': 'bug', 'subject': 'Notification issue', 'message': 'District notification was missing.',
            'app_version': '1.8.6+25', **overrides}


def test_guest_submission_uses_envelope_and_hides_internal_fields():
    response = APIClient().post('/api/v1/feedback/', payload(), format='json', HTTP_X_DEVICE_ID='guest-1')
    assert response.status_code == 201, response.content
    body = response.json()
    assert body['errors'] is None
    assert body['data']['status'] == 'open'
    assert not {'admin_notes', 'admin_reply', 'user', 'device_id', 'resolved_by'} & set(body['data'])
    item = Feedback.objects.get(pk=body['data']['id'])
    assert item.user is None
    assert item.device_id == 'guest-1'
    assert APIClient().get('/api/v1/feedback/').status_code == 405


def test_authenticated_submission_cannot_impersonate_owner_or_set_status(reader):
    client = APIClient()
    client.force_authenticate(reader)
    response = client.post('/api/v1/feedback/', payload(user=str(uuid.uuid4()), status='resolved',
                                                       admin_notes='injected'), format='json')
    assert response.status_code == 201
    item = Feedback.objects.get()
    assert item.user == reader
    assert item.status == 'open'
    assert item.admin_notes == ''


@pytest.mark.parametrize('changes,header', [
    ({}, ''), ({'device_id': 'body-id'}, 'header-id'),
    ({'subject': '   '}, 'guest-1'), ({'message': 'x' * 2001}, 'guest-1'),
    ({'type': 'unsupported'}, 'guest-1'), ({'content_type': 'article'}, 'guest-1'),
    ({'content_id': str(uuid.uuid4())}, 'guest-1'),
    ({'content_type': 'ad', 'content_id': str(uuid.uuid4())}, 'guest-1'),
])
def test_invalid_submission_returns_400(changes, header):
    response = APIClient().post('/api/v1/feedback/', payload(**changes), format='json', HTTP_X_DEVICE_ID=header)
    assert response.status_code == 400, response.content
    assert Feedback.objects.count() == 0


def test_linked_ad_and_body_device_supported():
    ad = AdBanner.objects.create(title='Test ad', image_url='https://example.com/ad.jpg')
    response = APIClient().post('/api/v1/feedback/', payload(
        type='ad_report', content_type='ad', content_id=str(ad.pk), device_id='body-device'), format='json')
    assert response.status_code == 201, response.content
    assert Feedback.objects.get().content_id == ad.pk


def test_device_throttle_survives_ip_change():
    client = APIClient()
    for index in range(5):
        response = client.post('/api/v1/feedback/', payload(), format='json',
                               HTTP_X_DEVICE_ID='same-device', REMOTE_ADDR=f'192.0.2.{index + 1}')
        assert response.status_code == 201
    response = client.post('/api/v1/feedback/', payload(), format='json',
                           HTTP_X_DEVICE_ID='same-device', REMOTE_ADDR='192.0.2.99')
    assert response.status_code == 429
    assert 'Retry-After' in response


def test_ip_throttle_survives_device_change():
    client = APIClient()
    for index in range(5):
        assert client.post('/api/v1/feedback/', payload(device_id=f'guest-{index}'), format='json').status_code == 201
    assert client.post('/api/v1/feedback/', payload(device_id='guest-new'), format='json').status_code == 429


def test_account_throttle_survives_ip_and_device_change(reader):
    client = APIClient()
    client.force_authenticate(reader)
    for index in range(6):
        response = client.post('/api/v1/feedback/', payload(device_id=f'device-{index}'), format='json',
                               REMOTE_ADDR=f'192.0.2.{index + 1}')
        assert response.status_code == (201 if index < 5 else 429)


def test_admin_permissions(reader, django_user_model):
    item = Feedback.objects.create(subject='Private', message='Sensitive account feedback', admin_notes='Private')
    paths = ['/admin/api/feedback/', '/admin/api/feedback/statistics/', f'/admin/api/feedback/{item.pk}/']
    guest = APIClient()
    for path in paths:
        assert guest.get(path).status_code == 401
    staff = django_user_model.objects.create_user(email='feedback-staff@example.com', password='test-pass',
                                                  admin_modules=['articles', 'ugc'])
    for user in (reader, staff):
        client = APIClient()
        client.force_authenticate(user)
        for path in paths:
            assert client.get(path).status_code == 403
        assert client.patch(paths[-1], {'status': 'resolved'}, format='json').status_code == 403
        assert client.delete(paths[-1]).status_code == 403
    assert Feedback.objects.filter(pk=item.pk, status='open').exists()


def test_admin_filters_pagination_and_statistics(admin_client, reader):
    Feedback.objects.create(user=reader, subject='Old', message='Old feedback', type='suggestion')
    target = Feedback.objects.create(user=reader, subject='Missing push', message='Check notifications', type='bug')
    Feedback.objects.create(subject='Closed', message='Handled', status='closed', type='bug')
    response = admin_client.get('/admin/api/feedback/', {'status': 'open', 'type': 'bug', 'search': 'push'})
    assert response.status_code == 200, response.content
    assert [row['id'] for row in response.json()['data']] == [str(target.pk)]
    assert response.json()['data'][0]['user_email'] == reader.email
    response = admin_client.get('/admin/api/feedback/', {'page_size': 1})
    assert response.json()['meta']['next']
    second = admin_client.get(response.json()['meta']['next'])
    assert second.status_code == 200
    assert second.json()['data'][0]['id'] != response.json()['data'][0]['id']
    stats = admin_client.get('/admin/api/feedback/statistics/').json()['data']
    assert stats['total'] == 3
    assert stats['statuses']['open'] == 2
    assert stats['statuses']['closed'] == 1
    assert stats['statuses']['resolved'] == 0
    assert admin_client.get('/admin/api/feedback/', {'search': reader.email}).status_code == 200


@pytest.mark.parametrize('query', [
    {'status': 'invalid'}, {'user_id': 'bad-id'}, {'date_from': 'invalid-date'},
    {'date_from': '2026-11-15', 'date_to': '2026-11-01'},
])
def test_invalid_admin_filters(admin_client, query):
    assert admin_client.get('/admin/api/feedback/', query).status_code == 400


def test_admin_resolution_reopen_and_immutable_submission(admin_client):
    item = Feedback.objects.create(subject='Issue', message='Original message')
    url = f'/admin/api/feedback/{item.pk}/'
    response = admin_client.patch(url, {'status': 'resolved', 'admin_reply': 'Please update your app.',
                                        'admin_notes': 'Checked the logs.'}, format='json')
    assert response.status_code == 200, response.content
    first_resolution = response.json()['data']['resolved_at']
    assert first_resolution
    assert response.json()['data']['resolved_by']
    assert admin_client.patch(url, {'admin_notes': 'Extra note'}, format='json').json()['data']['resolved_at'] == first_resolution
    assert admin_client.patch(url, {'subject': 'Overwrite'}, format='json').status_code == 400
    assert admin_client.patch(url, {'admin_reply': 'x' * 2001}, format='json').status_code == 400
    response = admin_client.patch(url, {'status': 'in_progress'}, format='json')
    assert response.json()['data']['resolved_at'] is None
    assert response.json()['data']['resolved_by'] is None
    assert admin_client.delete(url).status_code == 204
    assert admin_client.get(url).status_code == 404


def test_date_filters_and_deleted_user(admin_client, reader):
    item = Feedback.objects.create(user=reader, subject='Old', message='Old feedback')
    Feedback.objects.filter(pk=item.pk).update(created_at=timezone.now() - timedelta(days=3))
    Feedback.objects.create(subject='New', message='New feedback')
    response = admin_client.get('/admin/api/feedback/', {'date_from': timezone.localdate().isoformat()})
    assert len(response.json()['data']) == 1
    reader.delete()
    response = admin_client.get(f'/admin/api/feedback/{item.pk}/')
    assert response.status_code == 200
    assert response.json()['data']['user'] is None


def test_non_object_payload_is_validation_error():
    response = APIClient().post('/api/v1/feedback/', ['bad-payload'], format='json')
    assert response.status_code == 400

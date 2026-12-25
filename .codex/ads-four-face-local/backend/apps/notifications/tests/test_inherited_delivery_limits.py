from uuid import uuid4

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import DeviceSession
from apps.notifications.delivery import guest_allowed_ids
from apps.notifications.delivery_limits import apply_delivery_caps, effective_delivery_limits
from apps.notifications.models import GuestDeviceSession, Notification, NotificationLog, NotificationPreference
from apps.notifications.serializers import NotificationPreferenceAdminSerializer


@pytest.fixture
def account(django_user_model):
    return django_user_model.objects.create_user(email='inherited-limits@example.com', password='password')


def client_for(account):
    client = APIClient()
    client.force_authenticate(account)
    return client


@pytest.mark.django_db
@override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150, NOTIFICATION_DEFAULT_MAX_PER_DAY=1000)
def test_get_creates_inherited_preferences_and_displays_current_defaults(account):
    client = client_for(account)
    response = client.get('/api/v1/notifications/preferences/')
    assert response.status_code == 200
    assert response.json()['data']['max_per_hour'] == 150
    assert response.json()['data']['max_per_day'] == 1000
    pref = NotificationPreference.objects.get(user=account)
    assert pref.max_per_hour is None and pref.max_per_day is None
    with override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=200):
        assert client.get('/api/v1/notifications/preferences/').json()['data']['max_per_hour'] == 200
        assert NotificationPreferenceAdminSerializer(pref).data['max_per_hour'] == 200


@pytest.mark.django_db
@override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150, NOTIFICATION_DEFAULT_MAX_PER_DAY=1000)
def test_public_patch_preserves_server_limits_even_when_client_sends_null_or_zero(account):
    pref = NotificationPreference.objects.create(user=account, max_per_hour=3, max_per_day=15)
    client = client_for(account)
    response = client.patch('/api/v1/notifications/preferences/', {'articles': False}, format='json')
    assert response.status_code == 200
    pref.refresh_from_db()
    assert (pref.max_per_hour, pref.max_per_day) == (3, 15)
    response = client.patch('/api/v1/notifications/preferences/', {'max_per_hour': None}, format='json')
    assert response.status_code == 200
    assert response.json()['data']['max_per_hour'] == 3
    assert response.json()['data']['max_per_day'] == 15
    assert response.json()['data']['articles'] is False
    pref.refresh_from_db()
    assert pref.max_per_hour == 3
    response = client.patch('/api/v1/notifications/preferences/', {'max_per_day': 0}, format='json')
    assert response.status_code == 200
    assert response.json()['data']['max_per_day'] == 15
    pref.refresh_from_db()
    assert (pref.max_per_hour, pref.max_per_day) == (3, 15)


@pytest.mark.django_db
@override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150, NOTIFICATION_DEFAULT_MAX_PER_DAY=1000)
def test_first_patch_inherits_defaults_and_retains_snooze(account):
    from django.utils import timezone
    from datetime import timedelta
    client = client_for(account)
    response = client.patch('/api/v1/notifications/preferences/', {'enabled': False}, format='json')
    assert response.status_code == 200
    assert response.json()['data']['max_per_hour'] == 150
    pref = NotificationPreference.objects.get(user=account)
    pref.snoozed_until = timezone.now() + timedelta(hours=1)
    pref.save()
    client.patch('/api/v1/notifications/preferences/', {'enabled': True}, format='json')
    pref.refresh_from_db()
    assert pref.snoozed_until is not None
    assert pref.max_per_hour is None and pref.max_per_day is None


@pytest.mark.django_db
@override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150, NOTIFICATION_DEFAULT_MAX_PER_DAY=1000)
def test_authenticated_delivery_uses_inherited_limits_and_respects_explicit_caps(account):
    token = 'valid_inherited_user_token_abcdefghijklmnopqrstuvwxyz'
    DeviceSession.objects.create(user=account, device_id='inherit-device', fcm_token=token,
                                 refresh_token_jti=str(uuid4()))
    pref = NotificationPreference.objects.create(user=account)
    current = Notification.objects.create(title='New', body='Body')
    for i in range(5):
        previous = Notification.objects.create(title=f'Previous {i}', body='Body')
        NotificationLog.objects.create(notification=previous, fcm_token=token, status='success')
    ids = [str(account.pk)]
    preferences = {str(account.pk): pref}
    assert apply_delivery_caps(ids, preferences, current) == ids
    with override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=5):
        assert apply_delivery_caps(ids, preferences, current) == []
    pref.max_per_hour = 5
    assert apply_delivery_caps(ids, preferences, current) == []
    pref.max_per_hour = 0
    assert apply_delivery_caps(ids, preferences, current) == []


@pytest.mark.django_db
@override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150, NOTIFICATION_DEFAULT_MAX_PER_DAY=1000)
def test_guest_delivery_inherits_missing_and_null_values_preserves_zero_and_opt_out():
    device = GuestDeviceSession.objects.create(device_id='guest-inherited',
        fcm_token='valid_inherited_guest_token_abcdefghijklmnopqrstuvwxyz', preferences={'max_per_hour': None})
    current = Notification.objects.create(title='New', body='Body')
    for i in range(5):
        previous = Notification.objects.create(title=f'Previous {i}', body='Body')
        NotificationLog.objects.create(notification=previous, fcm_token=device.fcm_token, status='success')
    assert guest_allowed_ids([device], current) == {device.pk}
    with override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=5):
        assert guest_allowed_ids([device], current) == set()
    device.preferences = {'max_per_hour': 0}
    assert guest_allowed_ids([device], current) == set()
    device.preferences = {'enabled': False}
    assert guest_allowed_ids([device], current) == set()


@pytest.mark.django_db
def test_guest_registration_preserves_server_limits_and_ignores_client_limits():
    client = APIClient()
    payload = {'device_id': 'registration-inherit', 'fcm_token': 'valid_registration_token_abcdefghijklmnopqrstuvwxyz',
               'preferences': {'max_per_hour': 4, 'max_per_day': 20, 'ugc': False}}
    first = client.post('/api/v1/notifications/guest-device/', payload, format='json')
    assert first.status_code == 201, first.content
    device = GuestDeviceSession.objects.get(device_id=payload['device_id'])
    assert 'max_per_hour' not in device.preferences and 'max_per_day' not in device.preferences
    device.preferences.update(max_per_hour=4, max_per_day=20)
    device.save(update_fields=['preferences'])
    payload['installation_secret'] = first.json()['data']['installation_secret']
    payload['preferences'] = {'enabled': True}
    second = client.post('/api/v1/notifications/guest-device/', payload, format='json')
    assert second.status_code == 201, second.content
    device = GuestDeviceSession.objects.get(device_id=payload['device_id'])
    assert device.preferences['max_per_hour'] == 4
    assert device.preferences['max_per_day'] == 20
    assert device.preferences['ugc'] is False
    payload['preferences'] = {'max_per_hour': None}
    third = client.post('/api/v1/notifications/guest-device/', payload, format='json')
    assert third.status_code == 201, third.content
    device.refresh_from_db()
    assert device.preferences['max_per_hour'] == 4
    assert device.preferences['max_per_day'] == 20
    with override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150):
        assert effective_delivery_limits(device.preferences) == {'max_per_hour': 4, 'max_per_day': 20}


@pytest.mark.django_db
@override_settings(NOTIFICATION_DEFAULT_MAX_PER_HOUR=150, NOTIFICATION_DEFAULT_MAX_PER_DAY=1000)
@pytest.mark.parametrize('limits', [(5, 25), (0, 0), (None, None), ('invalid', -1)])
def test_public_first_patch_cannot_set_limits_but_retains_other_preferences(account, limits):
    response = client_for(account).patch('/api/v1/notifications/preferences/', {
        'max_per_hour': limits[0], 'max_per_day': limits[1],
        'enabled': False, 'sports': False, 'content_language': 'te',
        'quiet_hours_start': '22:00:00', 'quiet_hours_end': '06:00:00',
        'timezone': 'Asia/Kolkata',
    }, format='json')
    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert (data['max_per_hour'], data['max_per_day']) == (150, 1000)
    pref = NotificationPreference.objects.get(user=account)
    assert pref.max_per_hour is None and pref.max_per_day is None
    assert pref.enabled is False and pref.sports is False and pref.content_language == 'te'
    assert pref.quiet_hours_start.hour == 22 and pref.quiet_hours_end.hour == 6


@pytest.mark.django_db
@pytest.mark.parametrize('saved', [None, (150, 1000), (0, 0)])
def test_repeated_old_guest_registration_cannot_restore_legacy_limits(saved):
    from apps.notifications.services import NotificationService
    client = APIClient()
    payload = {'device_id': 'legacy-repeating',
        'fcm_token': 'valid_legacy_repeating_token_abcdefghijklmnopqrstuvwxyz',
        'preferences': {'max_per_hour': 5, 'max_per_day': 25, 'enabled': False, 'ugc': False},
        'state': 'Telangana', 'district': 'Vikarabad'}
    first = client.post('/api/v1/notifications/guest-device/', payload, format='json')
    assert first.status_code == 201, first.content
    device = GuestDeviceSession.objects.get(device_id=payload['device_id'])
    if saved is not None:
        device.preferences.update(max_per_hour=saved[0], max_per_day=saved[1])
        device.save(update_fields=['preferences'])
    payload['installation_secret'] = first.json()['data']['installation_secret']
    for _ in range(2):
        response = client.post('/api/v1/notifications/guest-device/', payload, format='json')
        assert response.status_code == 201, response.content
    # Internal callers cannot bypass the serializer's read-only fields either.
    NotificationService.register_guest_device(payload)
    device.refresh_from_db()
    assert (device.preferences.get('max_per_hour'), device.preferences.get('max_per_day')) == (saved or (None, None))
    assert device.preferences['enabled'] is False and device.preferences['ugc'] is False
    assert device.location_state == 'Telangana' and device.location_district == 'Vikarabad'


@pytest.mark.django_db
def test_guest_new_registration_does_not_persist_omitted_defaults():
    response = APIClient().post('/api/v1/notifications/guest-device/', {
        'device_id': 'new-inherited-device', 'fcm_token': 'valid_new_inherited_token_abcdefghijklmnopqrstuvwxyz',
        'preferences': {'enabled': True, 'ugc': False},
    }, format='json')
    assert response.status_code == 201, response.content
    prefs = GuestDeviceSession.objects.get(device_id='new-inherited-device').preferences
    assert 'max_per_hour' not in prefs and 'max_per_day' not in prefs
    assert prefs['ugc'] is False

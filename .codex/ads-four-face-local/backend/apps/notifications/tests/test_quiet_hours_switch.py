from datetime import datetime, time, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from apps.accounts.models import DeviceSession
from apps.notifications.delivery import guest_allowed_ids
from apps.notifications.delivery_limits import is_quiet_now
from apps.notifications.models import GuestDeviceSession, Notification, NotificationPreference
from apps.notifications.services import NotificationService


@pytest.fixture
def night():
    # 23:00 IST, within the saved 22:00-06:00 schedule.
    now = datetime(2026, 11, 19, 17, 30, tzinfo=dt_timezone.utc)
    with patch('django.utils.timezone.now', return_value=now):
        yield now


@pytest.mark.parametrize('enabled,blocked', [(True, True), (False, False)])
def test_quiet_hours_switch(settings, night, enabled, blocked):
    settings.NOTIFICATION_QUIET_HOURS_ENABLED = enabled
    preference = SimpleNamespace(
        quiet_hours_start=time(22), quiet_hours_end=time(6), timezone='Asia/Kolkata',
    )
    assert is_quiet_now(preference) is blocked


@pytest.mark.django_db
@pytest.mark.parametrize('enabled', [True, False])
def test_account_and_guest_recipient_collection(settings, night, django_user_model, enabled):
    settings.NOTIFICATION_QUIET_HOURS_ENABLED = enabled
    user = django_user_model.objects.create_user(email='quiet-switch@example.com', password='test-pass')
    account_token = 'valid_quiet_switch_account_token_abcdefghijklmnopqrstuvwxyz'
    guest_token = 'valid_quiet_switch_guest_token_abcdefghijklmnopqrstuvwxyz'
    DeviceSession.objects.create(
        user=user, device_id=str(uuid4()), fcm_token=account_token, refresh_token_jti=str(uuid4()),
    )
    preference = NotificationPreference.objects.create(
        user=user, quiet_hours_start=time(22), quiet_hours_end=time(6), timezone='Asia/Kolkata',
    )
    device = GuestDeviceSession.objects.create(
        device_id=str(uuid4()), fcm_token=guest_token,
        preferences={'quiet_hours_start': '22:00:00', 'quiet_hours_end': '06:00:00',
                     'timezone': 'Asia/Kolkata'},
    )
    notification = Notification.objects.create(title='Night update', body='News')
    tokens = set(NotificationService._collect_fcm_tokens(notification))
    assert tokens == (set() if enabled else {account_token, guest_token})
    preference.refresh_from_db()
    device.refresh_from_db()
    assert preference.quiet_hours_start == time(22)
    assert device.preferences['quiet_hours_start'] == '22:00:00'


@pytest.mark.django_db
@pytest.mark.parametrize('preferences', [
    {'enabled': False}, {'articles': False}, {'content_language': 'en'},
    {'max_per_hour': 0}, {'max_per_day': 0},
    {'snoozed_until': '2026-11-20T00:00:00+00:00'},
])
def test_bypass_keeps_guest_preferences_snooze_and_caps(settings, night, preferences):
    settings.NOTIFICATION_QUIET_HOURS_ENABLED = False
    device = GuestDeviceSession.objects.create(
        device_id=str(uuid4()), fcm_token='valid_quiet_switch_guest_token_abcdefghijklmnopqrstuvwxyz',
        preferences={'quiet_hours_start': '22:00:00', 'quiet_hours_end': '06:00:00', **preferences},
    )
    notification = Notification.objects.create(
        title='Night update', body='News', content_type='article', content_language='te',
    )
    assert not guest_allowed_ids([device], notification)


@pytest.mark.django_db
@pytest.mark.parametrize('preferences', [
    {'enabled': False}, {'articles': False}, {'content_language': 'en'},
    {'max_per_hour': 0}, {'max_per_day': 0}, {'snoozed_until': 'future'},
])
def test_bypass_keeps_account_preferences_snooze_and_caps(settings, night, django_user_model, preferences):
    settings.NOTIFICATION_QUIET_HOURS_ENABLED = False
    if preferences.get('snoozed_until') == 'future':
        preferences = {'snoozed_until': night + timedelta(hours=1)}
    user = django_user_model.objects.create_user(email='quiet-opt-out@example.com', password='test-pass')
    DeviceSession.objects.create(
        user=user, device_id=str(uuid4()),
        fcm_token='valid_quiet_switch_account_token_abcdefghijklmnopqrstuvwxyz', refresh_token_jti=str(uuid4()),
    )
    NotificationPreference.objects.create(
        user=user, quiet_hours_start=time(22), quiet_hours_end=time(6), **preferences,
    )
    notification = Notification.objects.create(
        title='Night update', body='News', content_type='article', content_language='te',
    )
    assert NotificationService._collect_fcm_tokens(notification) == []

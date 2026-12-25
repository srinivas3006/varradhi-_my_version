from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import DeviceSession, UserFollowedLocation
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village
from apps.notifications.models import Notification, NotificationPreference, NotificationSubscription, UserNotification
from apps.notifications.services import NotificationService


def _location_tree(prefix='notif'):
    state = State.objects.create(name_en=f'{prefix} Telangana', slug=f'{prefix}-telangana', code=f'{prefix}-ts')
    district = District.objects.create(state=state, name_en=f'{prefix} Suryapet', slug=f'{prefix}-suryapet')
    subdistrict = Subdistrict.objects.create(district=district, name_en=f'{prefix} Kodad', slug=f'{prefix}-kodad')
    village = Village.objects.create(subdistrict=subdistrict, name_en=f'{prefix} Mellacheruvu', slug=f'{prefix}-mellacheruvu')
    other_district = District.objects.create(state=state, name_en=f'{prefix} Hyderabad', slug=f'{prefix}-hyderabad')
    return state, district, subdistrict, village, other_district


def _user(django_user_model, email):
    return django_user_model.objects.create_user(email=email, password='pass12345', full_name=email.split('@')[0])


def _session(user, token):
    return DeviceSession.objects.create(
        user=user,
        device_id=f'device-{uuid4()}',
        device_name='Phone',
        device_type=DeviceSession.DeviceType.ANDROID,
        fcm_token=token,
        refresh_token_jti=f'jti-{uuid4()}',
    )


@pytest.mark.django_db
def test_canonical_village_subscription_receives_matching_notification_only(django_user_model):
    _state, _district, _subdistrict, village, _other_district = _location_tree('target-village')
    matching = _user(django_user_model, 'village-target@example.com')
    other = _user(django_user_model, 'village-other@example.com')
    _session(matching, 'valid_village_token_abcdefghijklmnopqrstuvwxyz')
    _session(other, 'valid_other_token_abcdefghijklmnopqrstuvwxyz')
    NotificationSubscription.objects.create(
        user=matching,
        subscription_type=NotificationSubscription.SubscriptionType.LOCATION,
        village=village,
    )
    notification = Notification.objects.create(
        title='Village alert',
        body='Local update',
        target_type=Notification.TargetType.ALL,
        target_data={'canonical_location': {'type': 'village', 'id': str(village.id)}},
    )

    tokens = NotificationService._collect_fcm_tokens(notification)

    assert tokens == ['valid_village_token_abcdefghijklmnopqrstuvwxyz']


@pytest.mark.django_db
def test_canonical_district_target_includes_user_home_village(django_user_model):
    _state, district, _subdistrict, village, _other_district = _location_tree('target-district')
    user = _user(django_user_model, 'district-home@example.com')
    user.canonical_village = village
    user.save(update_fields=['canonical_village', 'updated_at'])
    _session(user, 'valid_district_token_abcdefghijklmnopqrstuvwxyz')
    notification = Notification.objects.create(
        title='District alert',
        body='District update',
        target_type=Notification.TargetType.ALL,
        target_data={'canonical_location': {'type': 'district', 'id': str(district.id)}},
    )

    assert NotificationService._collect_fcm_tokens(notification) == ['valid_district_token_abcdefghijklmnopqrstuvwxyz']


@pytest.mark.django_db
def test_followed_location_is_eligible_for_hyperlocal_notification(django_user_model):
    _state, district, _subdistrict, _village, _other_district = _location_tree('target-followed')
    user = _user(django_user_model, 'followed-location@example.com')
    _session(user, 'valid_followed_token_abcdefghijklmnopqrstuvwxyz')
    UserFollowedLocation.objects.create(user=user, district=district)
    notification = Notification.objects.create(
        title='Followed district alert',
        body='District update',
        target_type=Notification.TargetType.ALL,
        target_data={'canonical_location': {'type': 'district', 'id': str(district.id)}},
    )

    assert NotificationService._collect_fcm_tokens(notification) == ['valid_followed_token_abcdefghijklmnopqrstuvwxyz']


@pytest.mark.django_db
def test_category_subscription_filters_notifications(django_user_model):
    user = _user(django_user_model, 'category-target@example.com')
    other = _user(django_user_model, 'category-other@example.com')
    _session(user, 'valid_category_token_abcdefghijklmnopqrstuvwxyz')
    _session(other, 'valid_category_other_token_abcdefghijklmnopqrstuvwxyz')
    category = Category.objects.create(name='Sports', slug='sports')
    NotificationSubscription.objects.create(
        user=user,
        subscription_type=NotificationSubscription.SubscriptionType.CATEGORY,
        category=category,
    )
    notification = Notification.objects.create(
        title='Sports update',
        body='Match update',
        target_type=Notification.TargetType.ALL,
        target_data={'category_target': {'category_id': str(category.id), 'category_slug': 'sports'}},
    )

    assert NotificationService._collect_fcm_tokens(notification) == ['valid_category_token_abcdefghijklmnopqrstuvwxyz']


@pytest.mark.django_db
def test_notification_preferences_can_opt_out_or_snooze(django_user_model):
    user = _user(django_user_model, 'optout@example.com')
    _session(user, 'valid_optout_token_abcdefghijklmnopqrstuvwxyz')
    NotificationPreference.objects.create(user=user, breaking_news=False)
    breaking = Notification.objects.create(
        title='Breaking',
        body='Alert',
        notification_type=Notification.NotificationType.BREAKING,
        target_type=Notification.TargetType.ALL,
    )

    assert NotificationService._collect_fcm_tokens(breaking) == []

    pref = user.notification_preference
    pref.breaking_news = True
    pref.snoozed_until = timezone.now() + timezone.timedelta(hours=1)
    pref.save(update_fields=['breaking_news', 'snoozed_until', 'updated_at'])

    assert NotificationService._collect_fcm_tokens(breaking) == []


@pytest.mark.django_db
def test_notification_preference_api_get_and_patch(django_user_model):
    user = _user(django_user_model, 'pref-api@example.com')
    client = APIClient()

    guest = client.get('/api/v1/notifications/preferences/')
    assert guest.status_code in {401, 403}

    client.force_authenticate(user)
    response = client.get('/api/v1/notifications/preferences/')
    assert response.status_code == 200, response.content
    assert response.json()['data']['enabled'] is True

    patched = client.patch('/api/v1/notifications/preferences/', {'local_news': False, 'max_per_day': 8}, format='json')
    assert patched.status_code == 200, patched.content
    assert patched.json()['data']['local_news'] is False
    assert patched.json()['data']['max_per_day'] == response.json()['data']['max_per_day']
    assert NotificationPreference.objects.get(user=user).max_per_day is None


@pytest.mark.django_db
def test_notification_subscription_api_create_list_delete_and_dedupe(django_user_model):
    _state, _district, _subdistrict, village, _other_district = _location_tree('sub-api')
    user = _user(django_user_model, 'sub-api@example.com')
    client = APIClient()
    client.force_authenticate(user)
    payload = {'subscription_type': 'location', 'village_id': str(village.id)}

    first = client.post('/api/v1/notifications/subscriptions/', payload, format='json')
    second = client.post('/api/v1/notifications/subscriptions/', payload, format='json')
    listed = client.get('/api/v1/notifications/subscriptions/')

    assert first.status_code == 201, first.content
    assert second.status_code == 201, second.content
    assert NotificationSubscription.objects.filter(user=user, is_active=True).count() == 1
    assert listed.status_code == 200, listed.content
    assert listed.json()['data'][0]['target_type'] == 'village'

    deleted = client.delete(f"/api/v1/notifications/subscriptions/{first.json()['data']['id']}/")
    assert deleted.status_code == 204, deleted.content
    assert NotificationSubscription.objects.filter(user=user, is_active=True).count() == 0


@pytest.mark.django_db
def test_notification_statistics_api_returns_user_counts(django_user_model):
    user = _user(django_user_model, 'stats-api@example.com')
    notification = Notification.objects.create(title='Stats', body='Body', status=Notification.StatusChoice.SENT)
    UserNotification.objects.create(user=user, notification=notification)
    NotificationSubscription.objects.create(user=user, subscription_type=NotificationSubscription.SubscriptionType.BREAKING)
    client = APIClient()
    client.force_authenticate(user)

    response = client.get('/api/v1/notifications/statistics/')

    assert response.status_code == 200, response.content
    assert response.json()['data']['unread_count'] == 1
    assert response.json()['data']['total_count'] == 1
    assert response.json()['data']['subscription_count'] == 1


@pytest.mark.django_db
def test_quiet_hours_prevent_notification_delivery(django_user_model, settings):
    settings.NOTIFICATION_QUIET_HOURS_ENABLED = True
    user = _user(django_user_model, 'quiet-hours@example.com')
    _session(user, 'valid_quiet_token_abcdefghijklmnopqrstuvwxyz')
    now = timezone.localtime(timezone.now()).time()
    NotificationPreference.objects.create(
        user=user,
        quiet_hours_start=now,
        quiet_hours_end=(timezone.localtime(timezone.now()) + timedelta(hours=1)).time(),
        timezone='Asia/Kolkata',
    )
    notification = Notification.objects.create(title='Quiet', body='Do not disturb')

    assert NotificationService._collect_fcm_tokens(notification) == []


@pytest.mark.django_db
def test_delivery_caps_prevent_over_sending(django_user_model):
    user = _user(django_user_model, 'delivery-cap@example.com')
    token = 'valid_cap_token_abcdefghijklmnopqrstuvwxyz'
    _session(user, token)
    NotificationPreference.objects.create(user=user, max_per_hour=1, max_per_day=10)
    previous = Notification.objects.create(title='Previous', body='Already sent')
    from apps.notifications.models import NotificationLog

    NotificationLog.objects.create(
        notification=previous,
        fcm_token=token,
        status=NotificationLog.DeliveryStatus.SUCCESS,
    )
    notification = Notification.objects.create(title='Capped', body='Should skip')

    assert NotificationService._collect_fcm_tokens(notification) == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('notification_type', 'event_type'),
    [
        (Notification.NotificationType.BREAKING, ''),
        (Notification.NotificationType.ALERT, 'ugc_approved'),
    ],
)
def test_priority_notifications_bypass_delivery_caps(
    django_user_model,
    notification_type,
    event_type,
):
    user = _user(django_user_model, f'priority-{notification_type}-{event_type or "news"}@example.com')
    token = f'valid_priority_token_{notification_type}_{event_type or "news"}_abcdefghijklmnopqrstuvwxyz'
    _session(user, token)
    NotificationPreference.objects.create(user=user, max_per_hour=1, max_per_day=1)
    previous = Notification.objects.create(title='Previous priority', body='Already sent')
    from apps.notifications.models import NotificationLog

    NotificationLog.objects.create(
        notification=previous,
        fcm_token=token,
        status=NotificationLog.DeliveryStatus.SUCCESS,
    )
    notification = Notification.objects.create(
        title='Priority delivery',
        body='Must bypass ordinary caps',
        notification_type=notification_type,
        event_type=event_type,
    )

    assert NotificationService._collect_fcm_tokens(notification) == [token]


@pytest.mark.django_db
def test_delivery_caps_use_environment_defaults_without_user_preferences(settings, django_user_model):
    settings.NOTIFICATION_DEFAULT_MAX_PER_HOUR = 2
    settings.NOTIFICATION_DEFAULT_MAX_PER_DAY = 10
    user = _user(django_user_model, 'environment-delivery-cap@example.com')
    token = 'valid_environment_cap_token_abcdefghijklmnopqrstuvwxyz'
    _session(user, token)
    from apps.notifications.models import NotificationLog

    for index in range(2):
        previous = Notification.objects.create(title=f'Previous {index}', body='Already sent')
        NotificationLog.objects.create(
            notification=previous,
            fcm_token=token,
            status=NotificationLog.DeliveryStatus.SUCCESS,
        )
    notification = Notification.objects.create(title='Capped by environment', body='Should skip')

    assert NotificationService._collect_fcm_tokens(notification) == []

    settings.NOTIFICATION_DEFAULT_MAX_PER_HOUR = 3
    assert NotificationService._collect_fcm_tokens(notification) == [token]

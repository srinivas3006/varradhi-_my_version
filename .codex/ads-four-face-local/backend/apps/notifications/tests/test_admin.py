from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import DeviceSession
from apps.categories.models import Category
from apps.notifications.admin import NotificationAdmin, NotificationAdminForm, UserNotificationAdmin
from apps.notifications.models import Notification, NotificationLog, NotificationPreference, NotificationSubscription, UserNotification


def _admin_user(django_user_model):
    return django_user_model.objects.create_user(
        email='notification-django-admin@example.com',
        password='pass12345',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )


def _normal_user(django_user_model, email='notification-normal@example.com'):
    return django_user_model.objects.create_user(
        email=email,
        password='pass12345',
        full_name='Notification User',
    )


@pytest.mark.django_db
def test_notification_event_type_defaults_to_empty_string():
    notification = Notification.objects.create(
        title='Default event type',
        body='The database must never receive NULL.',
    )

    notification.refresh_from_db()
    assert notification.event_type == ''


@pytest.mark.django_db
def test_admin_can_cancel_only_pending_notification(django_user_model):
    admin_user = _admin_user(django_user_model)
    pending = Notification.objects.create(title='Scheduled', body='Pending body')
    sent = Notification.objects.create(
        title='Sent', body='Sent body', status=Notification.StatusChoice.SENT,
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    cancelled = client.post(f'/admin/api/notifications/{pending.id}/cancel/')
    rejected = client.post(f'/admin/api/notifications/{sent.id}/cancel/')

    assert cancelled.status_code == 200, cancelled.content
    pending.refresh_from_db()
    assert pending.status == Notification.StatusChoice.CANCELLED
    assert rejected.status_code == 400


@pytest.mark.django_db(transaction=True)
def test_notification_admin_sets_creator_and_enqueues_immediate_send(
    monkeypatch,
    django_user_model,
):
    admin_user = _admin_user(django_user_model)
    request = RequestFactory().post('/admin/notifications/notification/add/')
    request.user = admin_user
    notification = Notification(
        title='Admin notification',
        body='Created from Django admin.',
        target_type=Notification.TargetType.ALL,
        target_data={},
    )
    queued = []
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda item: queued.append(str(item.id)),
    )

    NotificationAdmin(Notification, admin.site).save_model(
        request,
        notification,
        SimpleNamespace(),
        change=False,
    )

    notification.refresh_from_db()
    assert notification.created_by == admin_user
    assert queued == [str(notification.id)]


@pytest.mark.django_db
def test_notification_admin_keeps_scheduled_notification_pending(
    monkeypatch,
    django_user_model,
):
    admin_user = _admin_user(django_user_model)
    request = RequestFactory().post('/admin/notifications/notification/add/')
    request.user = admin_user
    notification = Notification(
        title='Scheduled admin notification',
        body='Wait for Celery Beat.',
        target_type=Notification.TargetType.ALL,
        target_data={},
        scheduled_at=timezone.now() + timedelta(hours=1),
    )
    queued = []
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda item: queued.append(str(item.id)),
    )

    NotificationAdmin(Notification, admin.site).save_model(
        request,
        notification,
        SimpleNamespace(),
        change=False,
    )

    assert queued == []
    assert notification.status == Notification.StatusChoice.PENDING


def test_notification_admin_form_rejects_invalid_segment_target():
    form = NotificationAdminForm(data={
        'title': 'Invalid segment',
        'body': 'Missing target users.',
        'notification_type': Notification.NotificationType.ALERT,
        'target_type': Notification.TargetType.SEGMENT,
        'target_data': {},
        'status': Notification.StatusChoice.PENDING,
        'total_sent': 0,
        'total_failed': 0,
    })

    assert not form.is_valid()
    assert 'target_data' in form.errors


def test_notification_admin_form_rejects_past_schedule():
    form = NotificationAdminForm(data={
        'title': 'Past notification',
        'body': 'Should not be scheduled in the past.',
        'notification_type': Notification.NotificationType.ALERT,
        'target_type': Notification.TargetType.ALL,
        'target_data': {},
        'scheduled_at': (timezone.now() - timedelta(minutes=1)).isoformat(),
        'status': Notification.StatusChoice.PENDING,
        'total_sent': 0,
        'total_failed': 0,
    })

    assert not form.is_valid()
    assert 'scheduled_at' in form.errors


@pytest.mark.django_db
def test_notification_admin_form_normalizes_empty_target_data_for_all_target(django_user_model):
    admin_user = _admin_user(django_user_model)
    form = NotificationAdminForm(data={
        'title': 'All users notification',
        'body': 'Blank target data should become an empty object.',
        'notification_type': Notification.NotificationType.ALERT,
        'target_type': Notification.TargetType.ALL,
        'target_data': '',
        'status': Notification.StatusChoice.PENDING,
        'total_sent': 0,
        'total_failed': 0,
        'created_by': str(admin_user.id),
    })

    assert form.is_valid(), form.errors
    assert form.cleaned_data['target_data'] == {}


@pytest.mark.django_db
def test_notification_admin_save_model_guard_converts_null_target_data(django_user_model):
    admin_user = _admin_user(django_user_model)
    request = RequestFactory().post('/admin/notifications/notification/add/')
    request.user = admin_user
    notification = Notification(
        title='Null target data notification',
        body='Should save with empty target object.',
        target_type=Notification.TargetType.ALL,
        target_data=None,
        scheduled_at=timezone.now() + timedelta(hours=1),
    )

    NotificationAdmin(Notification, admin.site).save_model(
        request,
        notification,
        SimpleNamespace(),
        change=False,
    )

    notification.refresh_from_db()
    assert notification.target_data == {}


@pytest.mark.django_db
def test_notification_admin_locks_content_after_dispatch(django_user_model):
    notification = Notification.objects.create(
        title='Already sent',
        body='Immutable delivery content.',
        status=Notification.StatusChoice.SENT,
    )
    request = RequestFactory().get('/admin/notifications/notification/')
    request.user = _admin_user(django_user_model)

    readonly = NotificationAdmin(
        Notification,
        admin.site,
    ).get_readonly_fields(request, notification)

    assert 'title' in readonly
    assert 'target_data' in readonly
    assert 'scheduled_at' in readonly


@pytest.mark.django_db
def test_admin_can_list_notification_preferences(django_user_model):
    admin_user = _admin_user(django_user_model)
    user = _normal_user(django_user_model)
    NotificationPreference.objects.create(user=user, enabled=False, local_news=False)
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get('/admin/api/notifications/preferences/')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['user_id'] == str(user.id)
    assert data[0]['user_email'] == user.email
    assert data[0]['enabled'] is False
    assert 'fcm_token' not in data[0]
    assert 'refresh_token_jti' not in data[0]


@pytest.mark.django_db
def test_admin_can_filter_notification_preferences_by_user_and_enabled(django_user_model):
    admin_user = _admin_user(django_user_model)
    user = _normal_user(django_user_model, 'preference-target@example.com')
    other = _normal_user(django_user_model, 'preference-other@example.com')
    NotificationPreference.objects.create(user=user, enabled=True)
    NotificationPreference.objects.create(user=other, enabled=False)
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get(f'/admin/api/notifications/preferences/?user={user.id}&is_enabled=true')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert [item['user_id'] for item in data] == [str(user.id)]


@pytest.mark.django_db
def test_admin_target_preview_returns_resolved_target(django_user_model):
    admin_user = _admin_user(django_user_model)
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.post('/api/v1/notifications/admin/target-preview/', {'target_scope': 'all'}, format='json')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['target_scope'] == 'all'
    assert data['target_type'] == Notification.TargetType.ALL
    assert data['target_data'] == {}


@pytest.mark.django_db
def test_admin_notification_preferences_pagination_works(django_user_model):
    admin_user = _admin_user(django_user_model)
    first_user = _normal_user(django_user_model, 'preference-page-one@example.com')
    second_user = _normal_user(django_user_model, 'preference-page-two@example.com')
    NotificationPreference.objects.create(user=first_user)
    NotificationPreference.objects.create(user=second_user)
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get('/admin/api/notifications/preferences/?page_size=1')

    assert response.status_code == 200, response.content
    payload = response.json()
    assert len(payload['data']) == 1
    assert payload['meta']['next']


@pytest.mark.django_db
def test_admin_can_list_and_filter_notification_subscriptions(django_user_model):
    admin_user = _admin_user(django_user_model)
    user = _normal_user(django_user_model, 'subscription-target@example.com')
    other = _normal_user(django_user_model, 'subscription-other@example.com')
    category = Category.objects.create(name='Politics', slug='admin-notification-politics')
    target = NotificationSubscription.objects.create(
        user=user,
        subscription_type=NotificationSubscription.SubscriptionType.CATEGORY,
        category=category,
    )
    NotificationSubscription.objects.create(
        user=other,
        subscription_type=NotificationSubscription.SubscriptionType.BREAKING,
    )
    DeviceSession.objects.create(
        user=user,
        device_id='admin-subscription-device',
        device_name='Android phone',
        device_type=DeviceSession.DeviceType.ANDROID,
        fcm_token='sensitive_fcm_token_should_not_be_returned',
        refresh_token_jti='sensitive-refresh-jti',
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get(
        f'/admin/api/notifications/subscriptions/?user={user.id}&subscription_type=category&target_type=category'
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert [item['id'] for item in data] == [str(target.id)]
    assert data[0]['user_email'] == user.email
    assert data[0]['target_type'] == 'category'
    assert data[0]['category_slug'] == category.slug
    assert data[0]['active_device_count'] == 1
    assert data[0]['device_types'] == ['android']
    assert 'fcm_token' not in data[0]
    assert 'refresh_token_jti' not in data[0]
    assert 'sensitive_fcm_token_should_not_be_returned' not in str(response.json())


@pytest.mark.django_db
def test_admin_can_retrieve_notification_subscription_detail(django_user_model):
    admin_user = _admin_user(django_user_model)
    user = _normal_user(django_user_model, 'subscription-detail@example.com')
    subscription = NotificationSubscription.objects.create(
        user=user,
        subscription_type=NotificationSubscription.SubscriptionType.LIVE,
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get(f'/admin/api/notifications/subscriptions/{subscription.id}/')

    assert response.status_code == 200, response.content
    assert response.json()['data']['id'] == str(subscription.id)
    assert response.json()['data']['subscription_type'] == 'live'


@pytest.mark.django_db
def test_notification_preference_and_subscription_admin_endpoints_require_admin(django_user_model):
    normal_user = _normal_user(django_user_model)
    client = APIClient()

    guest_preferences = client.get('/admin/api/notifications/preferences/')
    guest_subscriptions = client.get('/admin/api/notifications/subscriptions/')
    assert guest_preferences.status_code in {401, 403}
    assert guest_subscriptions.status_code in {401, 403}

    client.force_authenticate(normal_user)
    user_preferences = client.get('/admin/api/notifications/preferences/')
    user_subscriptions = client.get('/admin/api/notifications/subscriptions/')
    assert user_preferences.status_code == 403
    assert user_subscriptions.status_code == 403


@pytest.mark.django_db
def test_missing_admin_notification_subscription_returns_404_envelope(django_user_model):
    admin_user = _admin_user(django_user_model)
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get('/admin/api/notifications/subscriptions/00000000-0000-0000-0000-000000000000/')

    assert response.status_code == 404
    assert response.json()['errors']['code'] == 404


@pytest.mark.django_db
def test_existing_admin_notification_send_behavior_is_unchanged(monkeypatch, django_user_model):
    admin_user = _admin_user(django_user_model)
    client = APIClient()
    client.force_authenticate(admin_user)
    queued = []
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda item: queued.append(str(item.id)),
    )

    response = client.post(
        '/admin/api/notifications/send/',
        {
            'title': 'Existing send behavior',
            'body': 'Still queues immediate sends.',
            'notification_type': Notification.NotificationType.ALERT,
            'target_type': Notification.TargetType.ALL,
            'target_data': {},
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    assert queued == [response.json()['data']['id']]


@pytest.mark.django_db
def test_admin_can_list_notification_logs_without_raw_tokens(django_user_model):
    admin_user = _admin_user(django_user_model)
    user = _normal_user(django_user_model, 'notification-log-user@example.com')
    notification = Notification.objects.create(
        title='Loggable notification',
        body='Body',
        notification_type=Notification.NotificationType.LOCAL,
    )
    session = DeviceSession.objects.create(
        user=user,
        device_id='log-device',
        device_name='Phone',
        device_type=DeviceSession.DeviceType.ANDROID,
        fcm_token='raw_sensitive_fcm_token_abcdefghijklmnopqrstuvwxyz',
        refresh_token_jti='sensitive-refresh-jti-log',
    )
    NotificationLog.objects.create(
        notification=notification,
        device_session=session,
        fcm_token=session.fcm_token,
        status=NotificationLog.DeliveryStatus.SUCCESS,
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.get(
        f'/admin/api/notifications/logs/?notification={notification.id}&user={user.id}&status=success&notification_type=local'
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['notification_id'] == str(notification.id)
    assert data[0]['user_id'] == str(user.id)
    assert data[0]['token_preview']
    assert 'fcm_token' not in data[0]
    assert 'raw_sensitive_fcm_token' not in str(response.json())
    assert 'refresh_token_jti' not in str(response.json())


@pytest.mark.django_db
def test_admin_can_list_and_retrieve_user_notifications(django_user_model):
    admin_user = _admin_user(django_user_model)
    user = _normal_user(django_user_model, 'user-notification@example.com')
    notification = Notification.objects.create(
        title='Inbox notification',
        body='Body',
        notification_type=Notification.NotificationType.ALERT,
    )
    user_notification = UserNotification.objects.create(user=user, notification=notification, is_read=False)
    client = APIClient()
    client.force_authenticate(admin_user)

    listed = client.get(f'/admin/api/notifications/user-notifications/?user={user.id}&is_read=false')
    detail = client.get(f'/admin/api/notifications/user-notifications/{user_notification.id}/')

    assert listed.status_code == 200, listed.content
    assert listed.json()['data'][0]['id'] == str(user_notification.id)
    assert detail.status_code == 200, detail.content
    assert detail.json()['data']['notification_title'] == notification.title


@pytest.mark.django_db
def test_superuser_can_delete_user_notification_for_admin_cascade(django_user_model):
    admin_user = _admin_user(django_user_model)
    request = RequestFactory().post('/admin/notifications/notification/delete/')
    request.user = admin_user

    assert UserNotificationAdmin(UserNotification, admin.site).has_delete_permission(request)


@pytest.mark.django_db
def test_notification_log_and_user_notification_admin_endpoints_require_admin(django_user_model):
    normal_user = _normal_user(django_user_model, 'notification-diag-normal@example.com')
    client = APIClient()

    assert client.get('/admin/api/notifications/logs/').status_code in {401, 403}
    assert client.get('/admin/api/notifications/user-notifications/').status_code in {401, 403}

    client.force_authenticate(normal_user)
    assert client.get('/admin/api/notifications/logs/').status_code == 403
    assert client.get('/admin/api/notifications/user-notifications/').status_code == 403

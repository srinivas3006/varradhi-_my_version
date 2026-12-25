from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import DeviceSession
from apps.analytics.models import UserPreference
from apps.categories.models import Category
from apps.notifications.models import GuestDeviceSession, Notification, NotificationLog, UserNotification
from apps.notifications.serializers import NotificationCreateSerializer
from apps.notifications.services import NotificationService
from apps.notifications.tasks import (
    cleanup_invalid_fcm_tokens,
    dispatch_notification_task,
    send_scheduled_notifications,
)


@pytest.fixture
def admin_user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='notification-admin@example.com',
        password='pass12345',
        full_name='Notification Admin',
        is_admin=True,
    )


@pytest.fixture
def normal_user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='notification-user@example.com',
        password='pass12345',
        full_name='Notification User',
        is_admin=False,
    )


def _notification(**kwargs):
    defaults = {
        'title': 'Breaking News',
        'body': 'Important update',
        'target_type': Notification.TargetType.ALL,
    }
    defaults.update(kwargs)
    return Notification.objects.create(**defaults)


def _session(user, token='valid_fcm_token_abcdefghijklmnopqrstuvwxyz'):
    return DeviceSession.objects.create(
        user=user,
        device_id=f'device-{uuid4()}',
        device_name='Phone',
        device_type=DeviceSession.DeviceType.ANDROID,
        fcm_token=token,
        refresh_token_jti=f'jti-{token[-8:]}',
    )


@pytest.mark.django_db
def test_guest_device_registration_api_is_public():
    client = APIClient()

    response = client.post(
        '/api/v1/notifications/guest-device/',
        {
            'device_id': 'guest-device-1',
            'device_name': 'Pixel 8',
            'device_type': 'android',
            'app_version': '1.0.0',
            'fcm_token': 'valid_guest_fcm_token_abcdefghijklmnopqrstuvwxyz',
            'state': 'Telangana',
            'district': 'Hyderabad',
            'subdistrict': 'Khairatabad',
            'village': 'Khairatabad',
            'country': 'India',
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    assert response.json()['data']['device_id'] == 'guest-device-1'
    guest_device = GuestDeviceSession.objects.get(device_id='guest-device-1')
    assert guest_device.fcm_token == 'valid_guest_fcm_token_abcdefghijklmnopqrstuvwxyz'
    assert guest_device.location_district == 'Hyderabad'


@pytest.mark.django_db
def test_guest_device_registration_rejects_invalid_fcm_token():
    response = APIClient().post(
        '/api/v1/notifications/guest-device/',
        {
            'device_id': 'guest-device-invalid',
            'device_type': 'android',
            'fcm_token': 'bad token with spaces',
        },
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['details']['fcm_token'][0] == 'Invalid FCM token.'


@pytest.mark.django_db
def test_broadcast_collects_logged_in_and_guest_tokens(normal_user):
    _session(normal_user, token='valid_user_fcm_token_abcdefghijklmnopqrstuvwxyz')
    GuestDeviceSession.objects.create(
        device_id='guest-broadcast',
        device_type=GuestDeviceSession.DeviceType.ANDROID,
        fcm_token='valid_guest_fcm_token_abcdefghijklmnopqrstuvwxyz',
    )
    notification = _notification(target_type=Notification.TargetType.ALL)

    tokens = NotificationService._collect_fcm_tokens(notification)

    assert tokens == [
        'valid_user_fcm_token_abcdefghijklmnopqrstuvwxyz',
        'valid_guest_fcm_token_abcdefghijklmnopqrstuvwxyz',
    ]


@pytest.mark.django_db
def test_location_notification_collects_matching_guest_token_only():
    GuestDeviceSession.objects.create(
        device_id='guest-hyderabad',
        device_type=GuestDeviceSession.DeviceType.ANDROID,
        fcm_token='valid_hyderabad_guest_token_abcdefghijklmnopqrstuvwxyz',
        location_state='Telangana',
        location_district='Hyderabad',
    )
    GuestDeviceSession.objects.create(
        device_id='guest-suryapet',
        device_type=GuestDeviceSession.DeviceType.ANDROID,
        fcm_token='valid_suryapet_guest_token_abcdefghijklmnopqrstuvwxyz',
        location_state='Telangana',
        location_district='Suryapet',
    )
    notification = _notification(
        target_type=Notification.TargetType.SEGMENT,
        target_data={
            'user_ids': [],
            'target_scope': 'location',
            'location_target': {
                'type': 'district',
                'state': 'Telangana',
                'district': 'Hyderabad',
            },
        },
    )

    tokens = NotificationService._collect_fcm_tokens(notification)

    assert tokens == ['valid_hyderabad_guest_token_abcdefghijklmnopqrstuvwxyz']


@pytest.mark.django_db
def test_notification_create_api_admin_only(monkeypatch, admin_user, normal_user):
    calls = []
    monkeypatch.setattr('apps.notifications.services.NotificationService.send_notification', lambda notification: calls.append(str(notification.id)))
    payload = {'title': 'Alert', 'body': 'Body', 'target_type': 'all', 'target_data': {}}
    client = APIClient()

    anonymous = client.post('/api/v1/notifications/send/', payload, format='json')
    assert anonymous.status_code in {401, 403}

    client.force_authenticate(normal_user)
    forbidden = client.post('/api/v1/notifications/send/', payload, format='json')
    assert forbidden.status_code == 403

    client.force_authenticate(admin_user)
    response = client.post('/api/v1/notifications/send/', payload, format='json')

    assert response.status_code == 201, response.content
    assert Notification.objects.filter(title='Alert').exists()
    assert len(calls) == 1


@pytest.mark.django_db
def test_notification_list_and_detail_apis(admin_user):
    notification = _notification(created_by=admin_user)
    NotificationLog.objects.create(
        notification=notification,
        fcm_token='valid_fcm_token_abcdefghijklmnopqrstuvwxyz',
        status=NotificationLog.DeliveryStatus.SUCCESS,
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    list_response = client.get('/api/v1/notifications/')
    detail_response = client.get(f'/api/v1/notifications/{notification.id}/')

    assert list_response.status_code == 200, list_response.content
    assert detail_response.status_code == 200, detail_response.content
    assert detail_response.json()['data']['notification']['id'] == str(notification.id)
    assert detail_response.json()['data']['delivery_logs'][0]['status'] == NotificationLog.DeliveryStatus.SUCCESS


def test_notification_serializer_validation():
    segment = NotificationCreateSerializer(data={'title': 'A', 'body': 'B', 'target_type': 'segment', 'target_data': {}})
    single = NotificationCreateSerializer(data={'title': 'A', 'body': 'B', 'target_type': 'single', 'target_data': {}})

    assert not segment.is_valid()
    assert 'target_data' in segment.errors
    assert not single.is_valid()
    assert 'target_data' in single.errors


@pytest.mark.django_db
def test_dispatch_task_success_path(monkeypatch, normal_user):
    _session(normal_user)
    notification = _notification()
    monkeypatch.setattr('firebase_admin._apps', [object()])
    monkeypatch.setattr('apps.notifications.services.NotificationService._build_fcm_message', lambda notification, token: object())
    monkeypatch.setattr(
        'firebase_admin.messaging.send_each',
        lambda messages: SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None) for _ in messages]),
    )

    dispatch_notification_task(str(notification.id))

    notification.refresh_from_db()
    assert notification.status == Notification.StatusChoice.SENT
    assert notification.total_sent == 1
    assert NotificationLog.objects.filter(notification=notification, status=NotificationLog.DeliveryStatus.SUCCESS).count() == 1


@pytest.mark.django_db
def test_dispatch_task_batch_failure_logs_delivery_failure(monkeypatch, normal_user):
    _session(normal_user)
    notification = _notification()
    monkeypatch.setattr('firebase_admin._apps', [object()])
    monkeypatch.setattr('apps.notifications.services.NotificationService._build_fcm_message', lambda notification, token: object())
    monkeypatch.setattr('firebase_admin.messaging.send_each', lambda messages: (_ for _ in ()).throw(RuntimeError('fcm down')))

    dispatch_notification_task(str(notification.id))

    notification.refresh_from_db()
    assert notification.status == Notification.StatusChoice.FAILED
    assert notification.total_failed == 1


@pytest.mark.django_db
def test_firebase_initialization_failure_stays_retryable(monkeypatch):
    notification = _notification()
    monkeypatch.setattr('firebase_admin._apps', [])
    monkeypatch.setattr('firebase_admin.credentials.Certificate', lambda path: (_ for _ in ()).throw(RuntimeError('missing firebase')))

    with pytest.raises(Exception):
        dispatch_notification_task(str(notification.id))

    notification.refresh_from_db()
    assert notification.status == Notification.StatusChoice.PENDING


@pytest.mark.django_db
def test_dispatch_task_initializes_firebase_from_credentials_json(settings, monkeypatch, normal_user):
    _session(normal_user)
    notification = _notification()
    certificate_inputs = []
    initialized = []
    settings.FIREBASE_CREDENTIALS_JSON = '{"type":"service_account","project_id":"varadhi-test"}'
    settings.FIREBASE_CREDENTIALS_PATH = ''

    monkeypatch.setattr('firebase_admin._apps', [])
    monkeypatch.setattr('firebase_admin.credentials.Certificate', lambda value: certificate_inputs.append(value) or object())
    monkeypatch.setattr('firebase_admin.initialize_app', lambda cred: initialized.append(cred))
    monkeypatch.setattr('apps.notifications.services.NotificationService._build_fcm_message', lambda notification, token: object())
    monkeypatch.setattr(
        'firebase_admin.messaging.send_each',
        lambda messages: SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None) for _ in messages]),
    )

    dispatch_notification_task(str(notification.id))

    assert certificate_inputs == [{'type': 'service_account', 'project_id': 'varadhi-test'}]
    assert len(initialized) == 1
    notification.refresh_from_db()
    assert notification.status == Notification.StatusChoice.SENT


@pytest.mark.django_db
def test_dispatch_task_prefers_existing_credentials_path(settings, monkeypatch, normal_user):
    _session(normal_user)
    notification = _notification()
    certificate_inputs = []
    settings.FIREBASE_CREDENTIALS_PATH = '/run/secrets/firebase.json'
    settings.FIREBASE_CREDENTIALS_JSON = '{"type":"service_account","project_id":"varadhi-test"}'

    monkeypatch.setattr('firebase_admin._apps', [])
    monkeypatch.setattr('firebase_admin.credentials.Certificate', lambda value: certificate_inputs.append(value) or object())
    monkeypatch.setattr('firebase_admin.initialize_app', lambda cred: None)
    monkeypatch.setattr('apps.notifications.services.NotificationService._build_fcm_message', lambda notification, token: object())
    monkeypatch.setattr(
        'firebase_admin.messaging.send_each',
        lambda messages: SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None) for _ in messages]),
    )

    dispatch_notification_task(str(notification.id))

    assert certificate_inputs == ['/run/secrets/firebase.json']
    notification.refresh_from_db()
    assert notification.status == Notification.StatusChoice.SENT


@pytest.mark.django_db
def test_scheduled_notification_selection(monkeypatch, django_capture_on_commit_callbacks):
    due = _notification(scheduled_at=timezone.now() - timedelta(minutes=1))
    future = _notification(title='Future', scheduled_at=timezone.now() + timedelta(minutes=10))
    calls = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda notification_id: calls.append(notification_id))

    with django_capture_on_commit_callbacks(execute=True):
        count = send_scheduled_notifications()

    assert count == 1
    assert calls == [str(due.id)]
    assert str(future.id) not in calls


@pytest.mark.django_db
def test_invalid_token_cleanup(normal_user):
    valid_session = _session(normal_user, token='valid_fcm_token_abcdefghijklmnopqrstuvwxyz')
    blank_session = _session(normal_user, token='another_valid_fcm_token_abcdefghijklmnopqrstuvwxyz')
    guest_session = GuestDeviceSession.objects.create(
        device_id='guest-cleanup',
        device_type=GuestDeviceSession.DeviceType.ANDROID,
        fcm_token='valid_guest_cleanup_token_abcdefghijklmnopqrstuvwxyz',
    )

    updated = cleanup_invalid_fcm_tokens([valid_session.fcm_token, guest_session.fcm_token, '', None])

    valid_session.refresh_from_db()
    blank_session.refresh_from_db()
    guest_session.refresh_from_db()
    assert updated == 2
    assert valid_session.fcm_token == ''
    assert blank_session.fcm_token
    assert guest_session.fcm_token == ''
    assert guest_session.is_active is False


@pytest.mark.django_db
def test_dispatch_marks_not_registered_token_invalid_and_cleans_it(monkeypatch, normal_user):
    session = _session(normal_user, token='stale_fcm_token_abcdefghijklmnopqrstuvwxyz')
    notification = _notification()

    class FakeFcmError(Exception):
        code = 'NOT_FOUND'

        def __str__(self):
            return 'NotRegistered'

    monkeypatch.setattr('firebase_admin._apps', [object()])
    monkeypatch.setattr('apps.notifications.services.NotificationService._build_fcm_message', lambda notification, token: object())
    monkeypatch.setattr(
        'firebase_admin.messaging.send_each',
        lambda messages: SimpleNamespace(
            responses=[SimpleNamespace(success=False, exception=FakeFcmError()) for _ in messages]
        ),
    )
    monkeypatch.setattr(
        'apps.notifications.tasks.cleanup_invalid_fcm_tokens.delay',
        lambda tokens: cleanup_invalid_fcm_tokens(tokens),
    )

    dispatch_notification_task(str(notification.id))

    session.refresh_from_db()
    notification.refresh_from_db()
    log = NotificationLog.objects.get(notification=notification)
    assert notification.status == Notification.StatusChoice.FAILED
    assert notification.total_failed == 1
    assert log.status == NotificationLog.DeliveryStatus.INVALID_TOKEN
    assert log.error_code == 'not-found'
    assert session.fcm_token == ''


@pytest.mark.django_db
def test_token_validation_filters_empty_and_invalid_tokens(monkeypatch, normal_user):
    _session(normal_user, token='valid_fcm_token_abcdefghijklmnopqrstuvwxyz')
    _session(normal_user, token='bad token with spaces')
    notification = _notification(target_type=Notification.TargetType.SINGLE, target_data={'user_id': str(normal_user.id)})
    events = []
    monkeypatch.setattr('apps.notifications.services.structured_log', lambda level, message, **data: events.append((message, data)))

    tokens = NotificationService._collect_fcm_tokens(notification)

    assert tokens == ['valid_fcm_token_abcdefghijklmnopqrstuvwxyz']
    assert events[0][0] == 'notification_invalid_tokens_filtered'


@pytest.mark.django_db
def test_user_notification_inbox_lists_targeted_notifications(normal_user):
    broadcast = _notification(
        title='Broadcast',
        deep_link='screen://feed',
        status=Notification.StatusChoice.SENT,
    )
    targeted = _notification(
        title='Targeted',
        target_type=Notification.TargetType.SINGLE,
        target_data={'user_id': str(normal_user.id)},
        deep_link='article://local-story',
        status=Notification.StatusChoice.SENT,
    )
    _notification(
        title='Other User',
        target_type=Notification.TargetType.SINGLE,
        target_data={'user_id': str(uuid4())},
        status=Notification.StatusChoice.SENT,
    )
    from apps.notifications.models import NotificationDelivery
    for notification in [broadcast, targeted]:
        NotificationDelivery.objects.create(notification=notification, user=normal_user, token_hash='test-hash', fcm_token='test-token', status='success')
    client = APIClient()
    client.force_authenticate(normal_user)

    response = client.get('/api/v1/notifications/inbox/')

    assert response.status_code == 200, response.content
    titles = {item['title'] for item in response.json()['data']}
    assert titles == {'Broadcast', 'Targeted'}
    assert UserNotification.objects.filter(user=normal_user, notification__in=[broadcast, targeted]).count() == 2


@pytest.mark.django_db
def test_user_notification_detail_mark_read_and_unread_count(normal_user):
    notification = _notification(
        title='Open Me',
        deep_link='poll://123',
        status=Notification.StatusChoice.SENT,
    )
    inbox_item = UserNotification.objects.create(user=normal_user, notification=notification)
    client = APIClient()
    client.force_authenticate(normal_user)

    count_before = client.get('/api/v1/notifications/inbox/unread-count/')
    detail = client.get(f'/api/v1/notifications/inbox/{inbox_item.id}/')
    mark_read = client.post(f'/api/v1/notifications/inbox/{inbox_item.id}/read/')
    count_after = client.get('/api/v1/notifications/inbox/unread-count/')

    assert count_before.status_code == 200, count_before.content
    assert count_before.json()['data']['unread_count'] == 1
    assert detail.status_code == 200, detail.content
    assert detail.json()['data']['deep_link'] == 'poll://123'
    assert mark_read.status_code == 200, mark_read.content
    assert mark_read.json()['data']['is_read'] is True
    assert count_after.json()['data']['unread_count'] == 0


@pytest.mark.django_db
def test_user_notification_inbox_requires_auth():
    response = APIClient().get('/api/v1/notifications/inbox/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_admin_can_send_location_notification(monkeypatch, admin_user, django_user_model):
    queued = []
    monkeypatch.setattr('apps.notifications.services.NotificationService.send_notification', lambda notification: queued.append(str(notification.id)))
    suryapet_user = django_user_model.objects.create_user(
        email='suryapet-target@example.com',
        password='pass12345',
        location_state='Telangana',
        location_district='Suryapet',
    )
    django_user_model.objects.create_user(
        email='hyderabad-target@example.com',
        password='pass12345',
        location_state='Telangana',
        location_district='Hyderabad',
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.post(
        '/api/v1/notifications/send/',
        {
            'title': 'Suryapet Alert',
            'body': 'Local update',
            'target_scope': 'location',
            'state': 'Telangana',
            'district': 'Suryapet',
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    notification = Notification.objects.get(title='Suryapet Alert')
    assert notification.target_type == Notification.TargetType.SEGMENT
    assert notification.target_data['user_ids'] == [str(suryapet_user.id)]
    assert notification.target_data['location_target']['district'] == 'Suryapet'
    assert queued == [str(notification.id)]


@pytest.mark.django_db
def test_notification_category_target_stored_in_target_data(monkeypatch, admin_user, normal_user):
    monkeypatch.setattr('apps.notifications.services.NotificationService.send_notification', lambda notification: None)
    category = Category.objects.create(slug='health', name='Health')
    UserPreference.objects.create(user=normal_user, category_weights={'health': 1.0})
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.post(
        '/api/v1/notifications/send/',
        {
            'title': 'Health Tips',
            'body': 'Read latest health info',
            'target_scope': 'category',
            'category_slug': category.slug,
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    notification = Notification.objects.get(title='Health Tips')
    assert notification.target_data['category_target']['category_slug'] == 'health'
    assert notification.target_data['user_ids'] == [str(normal_user.id)]


@pytest.mark.django_db
def test_notification_target_preview_is_admin_only(admin_user, normal_user, django_user_model):
    django_user_model.objects.create_user(
        email='preview-suryapet@example.com',
        password='pass12345',
        location_state='Telangana',
        location_district='Suryapet',
    )
    payload = {'target_scope': 'location', 'state': 'Telangana', 'district': 'Suryapet'}
    client = APIClient()

    anonymous = client.post('/api/v1/notifications/admin/target-preview/', payload, format='json')
    assert anonymous.status_code in {401, 403}

    client.force_authenticate(normal_user)
    forbidden = client.post('/api/v1/notifications/admin/target-preview/', payload, format='json')
    assert forbidden.status_code == 403

    client.force_authenticate(admin_user)
    response = client.post('/api/v1/notifications/admin/target-preview/', payload, format='json')

    assert response.status_code == 200, response.content
    assert response.json()['data']['target_count'] == 1


@pytest.mark.django_db
def test_notification_target_preview_trims_and_ignores_case(admin_user, django_user_model):
    django_user_model.objects.create_user(
        email='preview-suryapet-case@example.com',
        password='pass12345',
        location_state='Telangana',
        location_district='Suryapet',
    )
    django_user_model.objects.create_user(
        email='preview-hyderabad-case@example.com',
        password='pass12345',
        location_state='Telangana',
        location_district='Hyderabad',
    )
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.post(
        '/api/v1/notifications/admin/target-preview/',
        {'target_scope': 'location', 'state': ' TELANGANA ', 'district': 'suryapet'},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert response.json()['data']['target_count'] == 1

@pytest.mark.django_db
def test_notification_enqueue_failure_remains_recoverable(monkeypatch, django_capture_on_commit_callbacks):
    notification = _notification()
    monkeypatch.setattr(
        'apps.notifications.tasks.dispatch_notification_task.delay',
        lambda notification_id: (_ for _ in ()).throw(RuntimeError('broker unavailable')),
    )

    with django_capture_on_commit_callbacks(execute=True):
        NotificationService.send_notification(notification)

    notification.refresh_from_db()
    assert notification.status == Notification.StatusChoice.PENDING


@pytest.mark.django_db
@pytest.mark.parametrize(
    'payload',
    [
        {
            'title': 'Missing location',
            'body': 'Body',
            'target_scope': 'location',
        },
        {
            'title': 'Missing category',
            'body': 'Body',
            'target_scope': 'category',
        },
        {
            'title': 'Missing explicit scope',
            'body': 'Body',
            'state': 'Telangana',
        },
    ],
)
def test_admin_notification_send_rejects_incomplete_targeting(admin_user, payload):
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.post('/admin/api/notifications/send/', payload, format='json')

    assert response.status_code == 400, response.content
    assert 'target_scope' in response.json()['errors']['details']
    assert not Notification.objects.filter(title=payload['title']).exists()


@pytest.mark.django_db
def test_admin_target_preview_rejects_incomplete_combined_target(admin_user):
    client = APIClient()
    client.force_authenticate(admin_user)

    response = client.post(
        '/admin/api/notifications/target-preview/',
        {'target_scope': 'category_location', 'category_slug': 'education'},
        format='json',
    )

    assert response.status_code == 400, response.content
    assert 'target_scope' in response.json()['errors']['details']

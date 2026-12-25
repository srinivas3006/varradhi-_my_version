from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import DeviceSession
from apps.articles.models import Article
from apps.categories.models import Category
from apps.notifications.devices import DeviceRegistrationService
from apps.notifications.models import GuestDeviceSession, Notification, NotificationDelivery, NotificationPreference, UserNotification
from apps.notifications.publication import PublicationNotificationService as Publications
from apps.notifications.serializers import GuestDeviceSessionRegisterSerializer
from apps.notifications.services import NotificationService
from apps.notifications.tasks import dispatch_notification_task, send_scheduled_notifications
from apps.posters.models import Poster, PosterImage
from apps.quotes.models import Quote
from apps.ugc.models import UserNewsSubmission, UserNewsSubmissionMedia


pytestmark = pytest.mark.django_db


@pytest.fixture
def publication_queue(settings, monkeypatch):
    settings.AUTOMATIC_PUBLICATION_NOTIFICATIONS = True
    queued = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda pk: queued.append(str(pk)))
    return queued


@pytest.fixture
def account(django_user_model):
    return django_user_model.objects.create_user(email='publication@example.com', full_name='Reader', password='test12345')


def session(user, suffix='one'):
    return DeviceSession.objects.create(user=user, device_id=str(uuid4()), fcm_token='valid_registration_token_abcdefghijklmnopqrstuvwxyz_' + suffix, refresh_token_jti=str(uuid4()))


def test_publication_once_and_no_approval_push(account, publication_queue, django_capture_on_commit_callbacks):
    article = Article.objects.create(title='News', content='News body', author=account, category=Category.objects.create(name='News', slug='news'), status='draft')
    article.status = 'approved'
    article.save()
    assert not Notification.objects.exists()
    with django_capture_on_commit_callbacks(execute=True):
        article.status = 'published'
        article.published_at = timezone.now()
        article.is_breaking = True
        article.save()
        for _ in range(10):
            Publications.record('article', article)
    notification = Notification.objects.get()
    assert publication_queue == [str(notification.pk)]
    assert notification.content_id == article.pk
    assert notification.notification_type == 'breaking'
    article.title = 'Edited'
    article.save()
    assert Notification.objects.count() == 1


def test_publication_rollback_has_no_event(publication_queue, django_capture_on_commit_callbacks):
    quote = Quote.objects.create(text='Ready', is_active=False)
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(RuntimeError), transaction.atomic():
            quote.is_active = True
            quote.save()
            assert Notification.objects.count() == 1
            raise RuntimeError('rollback')
    assert Notification.objects.count() == 0
    assert publication_queue == []


@pytest.mark.parametrize('kind', ['poster', 'quote'])
def test_activation_not_upload(kind, publication_queue):
    obj = Quote.objects.create(text='Quote') if kind == 'quote' else Poster.objects.create(title='Poster', image_url='https://cdn.example.com/a.jpg')
    assert not Notification.objects.exists()
    obj.is_active = False
    obj.save()
    obj.is_active = True
    obj.save()
    assert Notification.objects.get().content_type == kind


def test_gallery_only_poster_notifies_when_child_media_becomes_ready(publication_queue, django_capture_on_commit_callbacks):
    poster = Poster.objects.create(title='Gallery Poster', category='motivational', is_active=False)
    poster.is_active = True
    poster.save()
    assert not Notification.objects.exists()

    with django_capture_on_commit_callbacks(execute=True):
        PosterImage.objects.create(poster=poster, image_url='https://cdn.example.com/poster-slide.jpg')

    notification = Notification.objects.get(content_type='poster')
    assert notification.image_url == 'https://cdn.example.com/poster-slide.jpg'
    assert publication_queue == [str(notification.pk)]


def test_ugc_media_child_rechecks_publication_readiness(account, publication_queue, django_capture_on_commit_callbacks):
    submission = UserNewsSubmission.objects.create(
        user=account,
        mobile='9999999999',
        title='Local video',
        description='Submitted local video',
        content_type=UserNewsSubmission.ContentType.VIDEO,
        media_url='https://cdn.example.com/ugc.mp4',
        media_type=UserNewsSubmission.MediaType.VIDEO,
        media_metadata={'publication_level': 'global'},
        upload_status=UserNewsSubmission.UploadStatus.PROCESSING,
        validation_status=UserNewsSubmission.ValidationStatus.REVIEW_REQUIRED,
        location_lat=17.1,
        location_lon=78.1,
        status=UserNewsSubmission.Status.PENDING_REVIEW,
    )
    child = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.VIDEO,
        media_url='https://cdn.example.com/ugc.mp4',
        upload_status=UserNewsSubmission.UploadStatus.PROCESSING,
        validation_status=UserNewsSubmission.ValidationStatus.REVIEW_REQUIRED,
    )
    submission.status = UserNewsSubmission.Status.APPROVED
    submission.save(update_fields=['status', 'updated_at'])
    assert not Notification.objects.exists()

    with django_capture_on_commit_callbacks(execute=True):
        submission.upload_status = UserNewsSubmission.UploadStatus.READY
        submission.validation_status = UserNewsSubmission.ValidationStatus.VALID
        submission.save(update_fields=['upload_status', 'validation_status', 'updated_at'])
        child.upload_status = UserNewsSubmission.UploadStatus.READY
        child.validation_status = UserNewsSubmission.ValidationStatus.VALID
        child.save(update_fields=['upload_status', 'validation_status', 'updated_at'])

    notification = Notification.objects.get(content_type='ugc')
    assert notification.content_id == submission.pk
    assert publication_queue == [str(notification.pk)]


def test_guest_registration_ownership_and_preferences():
    serializer = GuestDeviceSessionRegisterSerializer(data={
        'device_id': 'secure-installation', 'fcm_token': 'valid_token_abcdefghijklmnopqrstuvwxyz',
        'preferences': {'enabled': False, 'quiet_hours_start': '22:00:00', 'content_language': 'en'},
    })
    assert serializer.is_valid(), serializer.errors
    device = NotificationService.register_guest_device(serializer.validated_data)
    assert device.preferences['quiet_hours_start'] == '22:00:00'
    assert device.preferences['enabled'] is False
    secret = device.registration_secret
    with pytest.raises(PermissionDenied):
        NotificationService.register_guest_device({'device_id': device.device_id, 'fcm_token': 'another_token_abcdefghijklmnopqrstuvwxyz'})
    updated = NotificationService.register_guest_device({'device_id': device.device_id, 'fcm_token': 'another_token_abcdefghijklmnopqrstuvwxyz', 'installation_secret': secret})
    assert updated.preferences['enabled'] is False


def test_guest_registration_recovers_empty_orphan_installation():
    GuestDeviceSession.objects.create(device_id='deleted-account-device', fcm_token='', secret_hash='', owner=None)

    device = NotificationService.register_guest_device({
        'device_id': 'deleted-account-device',
        'fcm_token': 'fresh_token_abcdefghijklmnopqrstuvwxyz',
    })

    assert device.fcm_token == 'fresh_token_abcdefghijklmnopqrstuvwxyz'
    assert device.owner_id is None
    assert device.registration_secret


def test_handoff_rotation_logout(account):
    device = NotificationService.register_guest_device({'device_id': 'handoff', 'fcm_token': 'handoff_token_abcdefghijklmnopqrstuvwxyz'})
    secret = device.registration_secret
    DeviceRegistrationService.bind(account, {'device_id': device.device_id, 'fcm_token': device.fcm_token, 'installation_secret': secret})
    current = DeviceSession.objects.create(user=account, device_id=device.device_id, fcm_token=device.fcm_token, refresh_token_jti='handoff-jti')
    campaign = Notification.objects.create(title='News', body='Body', target_type='all')
    assert len(NotificationService._collect_fcm_tokens(campaign)) == 1
    DeviceRegistrationService.rotate(account, current.pk, 'rotated_token_abcdefghijklmnopqrstuvwxyz', secret)
    current.refresh_from_db()
    DeviceRegistrationService.release(account, [current])
    current.deactivate()
    device.refresh_from_db()
    assert device.owner_id is None and device.is_active
    assert NotificationService._collect_fcm_tokens(campaign) == [device.fcm_token]


def firebase(monkeypatch, outcomes):
    import firebase_admin
    import firebase_admin.messaging as messaging
    monkeypatch.setattr(firebase_admin, '_apps', {'test': object()})
    calls = []
    def send(messages):
        calls.append(messages)
        return SimpleNamespace(responses=[SimpleNamespace(success=ok, exception=None if ok else RuntimeError('rejected')) for ok in outcomes[:len(messages)]])
    monkeypatch.setattr(messaging, 'send_each', send)
    return calls


def test_dispatch_claim_retry_only_failed(account, monkeypatch, django_capture_on_commit_callbacks):
    session(account, 'one')
    session(account, 'two')
    notification = Notification.objects.create(title='News', body='Body', target_type='all')
    calls = firebase(monkeypatch, [True, False])
    dispatch_notification_task(str(notification.pk))
    dispatch_notification_task(str(notification.pk))
    assert len(calls) == 1
    notification.refresh_from_db()
    assert notification.status == 'partial'
    assert notification.deliveries.filter(status='success').count() == 1
    assert UserNotification.objects.filter(user=account, notification=notification).count() == 1
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda pk: None)
    with django_capture_on_commit_callbacks(execute=True):
        NotificationService.retry_failed(notification)
    dispatch_notification_task(str(notification.pk))
    assert len(calls[-1]) == 1
    assert notification.deliveries.filter(status='success').count() == 2


def test_timeout_is_unknown_and_not_retryable(account, monkeypatch):
    session(account)
    notification = Notification.objects.create(title='News', body='Body', target_type='all')
    firebase(monkeypatch, [])
    dispatch_notification_task(str(notification.pk))
    assert notification.deliveries.get().status == 'unknown'
    notification.refresh_from_db()
    with pytest.raises(ValidationError, match='safely retryable'):
        NotificationService.retry_failed(notification)
    assert not UserNotification.objects.filter(notification=notification).exists()


def test_zero_recipient_dispatch_has_explicit_status(monkeypatch):
    notification = Notification.objects.create(title='No audience', body='Body', target_type='all')
    calls = firebase(monkeypatch, [])

    dispatch_notification_task(str(notification.pk))

    notification.refresh_from_db()
    assert calls == []
    assert notification.status == 'no_recipients'
    assert notification.total_sent == 0
    assert notification.total_failed == 0
    assert notification.recipients_built is True
    assert not notification.deliveries.exists()


def test_retry_rebuilds_sent_zero_delivery_notification(account, monkeypatch, django_capture_on_commit_callbacks):
    session(account)
    notification = Notification.objects.create(
        title='Recovered',
        body='Body',
        target_type='all',
        status='sent',
        recipients_built=True,
        total_sent=0,
        total_failed=0,
        sent_at=timezone.now(),
    )
    queued = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda pk: queued.append(pk))

    with django_capture_on_commit_callbacks(execute=True):
        NotificationService.retry_failed(notification)

    notification.refresh_from_db()
    assert queued == [str(notification.pk)]
    assert notification.status == 'pending'
    assert notification.recipients_built is False
    assert notification.recipient_cursor == {}


def test_publication_record_requeues_existing_sent_zero_ugc(account, publication_queue, django_capture_on_commit_callbacks):
    submission = UserNewsSubmission.objects.create(
        user=account,
        mobile='9999999999',
        title='Recovered UGC',
        description='Ready UGC',
        content_type=UserNewsSubmission.ContentType.TEXT,
        media_metadata={'publication_level': 'global'},
        location_lat=17.1,
        location_lon=78.1,
        status=UserNewsSubmission.Status.PENDING_REVIEW,
    )
    notification = Notification.objects.create(
        event_key=f'publication:ugc:{submission.pk}',
        content_type='ugc',
        content_id=submission.pk,
        content_language='te',
        title=submission.title,
        body=submission.description,
        target_type='all',
        status='sent',
        recipients_built=True,
        total_sent=0,
        total_failed=0,
        sent_at=timezone.now(),
    )
    UserNewsSubmission.objects.filter(pk=submission.pk).update(status=UserNewsSubmission.Status.APPROVED)
    submission.refresh_from_db()

    with django_capture_on_commit_callbacks(execute=True):
        recovered = Publications.record('ugc', submission)

    notification.refresh_from_db()
    assert recovered.pk == notification.pk
    assert notification.status == 'pending'
    assert notification.recipients_built is False
    assert publication_queue == [str(notification.pk)]


def test_pending_recovery_and_inflight_not_replayed(monkeypatch, django_capture_on_commit_callbacks):
    notification = Notification.objects.create(title='Recovery', body='Body', status='processing', claimed_at=timezone.now() - timedelta(hours=1), recipients_built=True)
    NotificationDelivery.objects.create(notification=notification, fcm_token='private-token', token_hash='hash', status='processing')
    calls = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda pk: calls.append(pk))
    with django_capture_on_commit_callbacks(execute=True):
        send_scheduled_notifications()
    assert calls == [str(notification.pk)]
    assert notification.deliveries.get().status == 'unknown'


def test_optout_and_language_authoritative(account):
    session(account)
    NotificationPreference.objects.create(user=account, enabled=False, content_language='en')
    notification = Notification.objects.create(title='News', body='Body', target_type='all', content_language='te')
    assert NotificationService._collect_fcm_tokens(notification) == []
    NotificationPreference.objects.filter(user=account).update(enabled=True)
    assert NotificationService._collect_fcm_tokens(notification) == []


def test_article_publication_audience_respects_district_coverage(django_user_model, account):
    matching = django_user_model.objects.create_user(
        email='district-reader@example.com',
        password='test12345',
        location_state='Telangana',
        location_district='Vikarabad',
    )
    outside = django_user_model.objects.create_user(
        email='outside-reader@example.com',
        password='test12345',
        location_state='Telangana',
        location_district='Hyderabad',
    )
    matching_session = session(matching, 'district-match')
    session(outside, 'district-outside')
    article = Article.objects.create(
        title='District publication',
        content='District publication body',
        author=account,
        category=Category.objects.create(name='District', slug='district'),
        status='published',
        published_at=timezone.now(),
        coverage_level=Article.CoverageLevel.DISTRICT,
        state='Telangana',
        district='Vikarabad',
    )
    notification = Notification.objects.create(
        title=article.title,
        body=article.content,
        target_type='all',
        content_type='article',
        content_id=article.pk,
    )

    assert NotificationService._collect_fcm_tokens(notification) == [matching_session.fcm_token]


def test_article_publication_audience_respects_district_coverage_for_guests(account):
    matching = GuestDeviceSession.objects.create(
        device_id='district-guest-match',
        fcm_token='valid_guest_token_abcdefghijklmnopqrstuvwxyz_match',
        location_state='Telangana',
        location_district='Vikarabad',
    )
    GuestDeviceSession.objects.create(
        device_id='district-guest-outside',
        fcm_token='valid_guest_token_abcdefghijklmnopqrstuvwxyz_outside',
        location_state='Telangana',
        location_district='Hyderabad',
    )
    article = Article.objects.create(
        title='Guest district publication',
        content='Guest district publication body',
        author=account,
        category=Category.objects.create(name='Guest District', slug='guest-district'),
        status='published',
        published_at=timezone.now(),
        coverage_level=Article.CoverageLevel.DISTRICT,
        state='Telangana',
        district='Vikarabad',
    )
    notification = Notification.objects.create(
        title=article.title,
        body=article.content,
        target_type='all',
        content_type='article',
        content_id=article.pk,
    )

    assert NotificationService._collect_fcm_tokens(notification) == [matching.fcm_token]


def test_public_exact_details_do_not_expose_inactive_content():
    client = APIClient()
    quote = Quote.objects.create(text='Quote', author='Author', is_active=True)
    response = client.get(f'/api/v1/quotes/{quote.pk}/')
    assert response.status_code == 200
    assert response.json()['data']['id'] == str(quote.pk)
    quote.is_active = False
    quote.save()
    assert client.get(f'/api/v1/quotes/{quote.pk}/').status_code == 404
    poster = Poster.objects.create(title='Poster', image_url='https://cdn.example.com/a.jpg', is_active=False)
    assert client.get(f'/api/v1/posters/{poster.pk}/').status_code == 404


def test_payload_preserves_audience_and_adds_identity():
    notification = Notification(title='Title', body='Body', target_type='all', notification_type='breaking', content_type='article', content_id=uuid4(), content_slug='news')
    message = NotificationService._build_fcm_message(notification, 'valid_token_abcdefghijklmnopqrstuvwxyz')
    assert message.data['type'] == 'all'
    assert message.data['schema_version'] == '2'
    assert message.data['content_id'] == str(notification.content_id)
    assert message.android.priority == 'high'


def test_payload_prefers_event_type_for_client_routing():
    notification = Notification(
        title='Approved',
        body='Your submission was approved.',
        target_type='single',
        notification_type='alert',
        event_type='ugc_approved',
        content_type='ugc',
        content_id=uuid4(),
    )
    message = NotificationService._build_fcm_message(notification, 'valid_token_abcdefghijklmnopqrstuvwxyz')
    assert message.data['notification_type'] == 'ugc_approved'
    assert message.data['delivery_category'] == 'alert'

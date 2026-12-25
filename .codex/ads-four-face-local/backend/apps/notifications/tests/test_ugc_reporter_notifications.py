import pytest

from apps.notifications.models import Notification
from apps.notifications.services import HyperlocalNotificationTargetingService, UGCReporterNotificationService
from apps.notifications.publication import PublicationNotificationService
from apps.ugc.models import UserNewsSubmission
from apps.ugc.services.moderation_service import ModerationService


@pytest.fixture
def reporter(db, django_user_model):
    return django_user_model.objects.create_user(
        email='notification-reporter@example.com',
        password='pass12345',
        full_name='Notification Reporter',
    )


@pytest.fixture
def submission(reporter):
    return UserNewsSubmission.objects.create(
        user=reporter,
        mobile='9876543210',
        title='Reporter status test',
        description='Status notification test.',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        status=UserNewsSubmission.Status.PENDING_REVIEW,
        mobile_verified=True,
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('status', 'event_type'),
    [
        (UserNewsSubmission.Status.PENDING_REVIEW, 'submission_pending'),
        (UserNewsSubmission.Status.UNDER_REVIEW, 'ugc_under_review'),
        (UserNewsSubmission.Status.FLAGGED, 'ugc_under_review'),
        (UserNewsSubmission.Status.APPROVED, 'ugc_approved'),
        (UserNewsSubmission.Status.REJECTED, 'ugc_rejected'),
    ],
)
def test_reporter_status_notification_is_single_user_and_routable(monkeypatch, submission, status, event_type):
    queued = []
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda notification: queued.append(notification.pk),
    )
    notification = UGCReporterNotificationService.notify(
        submission,
        status=status,
        transition_id=f'transition-{status}',
    )

    assert notification.event_type == event_type
    assert notification.target_type == Notification.TargetType.SINGLE
    assert notification.target_data == {'user_id': str(submission.user_id)}
    assert notification.content_type == 'ugc'
    assert notification.content_id == submission.id
    assert notification.deep_link == f'/ugc/reporter/submissions/{submission.id}/status/'
    assert queued == [notification.pk]


@pytest.mark.django_db
def test_reporter_status_notification_is_idempotent(monkeypatch, submission):
    queued = []
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda notification: queued.append(notification.pk),
    )
    first = UGCReporterNotificationService.notify(submission, transition_id='same-transition')
    second = UGCReporterNotificationService.notify(submission, transition_id='same-transition')

    assert first.pk == second.pk
    assert queued == [first.pk]


@pytest.mark.django_db
def test_private_reporter_notification_is_dispatchable_only_to_owner(monkeypatch, submission):
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda notification: None,
    )
    notification = UGCReporterNotificationService.notify(submission, transition_id='private-status')

    assert PublicationNotificationService.dispatchable(notification) is True
    notification.target_data = {'user_id': '00000000-0000-0000-0000-000000000000'}
    assert PublicationNotificationService.dispatchable(notification) is False


@pytest.mark.django_db
def test_reporter_notification_ignores_publication_area_for_owner(monkeypatch, submission, reporter):
    reporter.location_state = 'Andhra Pradesh'
    reporter.save(update_fields=['location_state'])
    submission.state = 'Telangana'
    submission.media_metadata = {'publication_level': 'state'}
    submission.save(update_fields=['state', 'media_metadata'])
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda notification: None,
    )
    notification = UGCReporterNotificationService.notify(submission, transition_id='area-mismatch')

    recipient_ids = HyperlocalNotificationTargetingService.resolve_recipient_user_ids(notification)

    assert recipient_ids == [str(reporter.id)]


@pytest.mark.django_db(transaction=True)
def test_moderation_transition_creates_reporter_notification(monkeypatch, submission):
    monkeypatch.setattr(
        'apps.notifications.services.NotificationService.send_notification',
        lambda notification: None,
    )

    ModerationService.approve(submission)

    notification = Notification.objects.get(event_type='ugc_approved')
    assert notification.target_data == {'user_id': str(submission.user_id)}

import pytest
from rest_framework.test import APIClient

from apps.articles.models import Article
from apps.categories.models import Category
from apps.notifications.models import Notification
from apps.notifications.services import ApprovalNotificationService
from apps.notifications.services import NotificationTargetingService
from apps.ugc.models import UserNewsSubmission


@pytest.fixture(autouse=True)
def publication_notifications(settings, monkeypatch):
    settings.AUTOMATIC_PUBLICATION_NOTIFICATIONS = True
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda pk: None)


@pytest.fixture
def admin_user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='phase4-admin@example.com',
        password='pass12345',
        full_name='Phase4 Admin',
        is_admin=True,
        is_staff=True,
    )


@pytest.fixture
def normal_user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='phase4-user@example.com',
        password='pass12345',
        full_name='Phase4 User',
        is_admin=False,
        is_staff=False,
    )


@pytest.fixture
def category(db):
    return Category.objects.create(slug='phase4', name='Phase4')


def _client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _article(category, author, status=Article.StatusChoice.IN_REVIEW, slug='phase4-article'):
    return Article.objects.create(
        title='Phase4 Article',
        slug=slug,
        summary='Phase4 summary',
        content='Phase4 content',
        category=category,
        author=author,
        status=status,
        language='en',
    )


def _submission(user, status=UserNewsSubmission.Status.PENDING_REVIEW):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title='Phase4 UGC',
        description='Phase4 UGC description.',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        district='Hyderabad',
        state='Telangana',
        mobile_verified=True,
        status=status,
    )


@pytest.mark.django_db
def test_article_approve_without_checkbox_creates_no_notification(admin_user, category):
    article = _article(category, admin_user)

    response = _client_for(admin_user).post(f'/admin/api/articles/{article.id}/approve/', {'notes': 'Approved.'}, format='json')

    assert response.status_code == 200, response.content
    assert Notification.objects.count() == 0


@pytest.mark.django_db
def test_article_approve_with_checkbox_does_not_publish_notification(monkeypatch, admin_user, category):
    article = _article(category, admin_user)
    queued = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda notification_id: queued.append(notification_id))

    response = _client_for(admin_user).post(
        f'/admin/api/articles/{article.id}/approve/',
        {
            'send_push_notification': True,
            'notification_title': 'Custom title',
            'notification_body': 'Custom body',
            'notification_type': Notification.NotificationType.BREAKING,
            'notification_target': 'all',
        },
        format='json',
    )

    assert response.status_code == 200, response.content
    assert not Notification.objects.exists()
    assert queued == []


@pytest.mark.django_db
def test_article_publish_with_checkbox_creates_notification(monkeypatch, admin_user, category, django_capture_on_commit_callbacks):
    article = _article(category, admin_user, status=Article.StatusChoice.APPROVED, slug='phase4-publish')
    queued = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda notification_id: queued.append(notification_id))

    with django_capture_on_commit_callbacks(execute=True):
        response = _client_for(admin_user).post(
            f'/admin/api/articles/{article.id}/publish/',
            {'send_push_notification': True, 'notification_target': 'all'},
            format='json',
        )

    assert response.status_code == 200, response.content
    notification = Notification.objects.get()
    assert notification.title == article.title
    assert queued == [str(notification.id)]


@pytest.mark.django_db
def test_non_admin_cannot_trigger_approval_push(normal_user, category):
    article = _article(category, normal_user)

    response = _client_for(normal_user).post(
        f'/admin/api/articles/{article.id}/approve/',
        {'send_push_notification': True},
        format='json',
    )

    assert response.status_code in {401, 403}
    assert Notification.objects.count() == 0


@pytest.mark.django_db
def test_ugc_approve_with_checkbox_creates_notification_and_queues(monkeypatch, admin_user, normal_user, django_capture_on_commit_callbacks):
    submission = _submission(normal_user)
    queued = []
    monkeypatch.setattr('apps.notifications.tasks.dispatch_notification_task.delay', lambda notification_id: queued.append(notification_id))

    with django_capture_on_commit_callbacks(execute=True):
        response = _client_for(admin_user).post(
            f'/admin/api/ugc/submissions/{submission.id}/approve/',
            {'send_push_notification': True, 'notification_type': Notification.NotificationType.LOCAL},
            format='json',
        )

    assert response.status_code == 200, response.content
    reader_notification = Notification.objects.get(event_type='citizen_news')
    reporter_notification = Notification.objects.get(event_type='ugc_approved')
    assert reader_notification.title == submission.title
    assert reader_notification.notification_type == Notification.NotificationType.ALERT
    assert reporter_notification.target_data == {'user_id': str(normal_user.id)}
    assert set(queued) == {str(reader_notification.id), str(reporter_notification.id)}


@pytest.mark.django_db
def test_ugc_reject_and_flag_with_checkbox_do_not_send_push(admin_user, normal_user):
    flagged_submission = _submission(normal_user)
    rejected_submission = _submission(normal_user)
    client = _client_for(admin_user)

    flag = client.post(
        f'/admin/api/ugc/submissions/{flagged_submission.id}/flag/',
        {'send_push_notification': True},
        format='json',
    )
    reject = client.post(
        f'/admin/api/ugc/submissions/{rejected_submission.id}/reject/',
        {'send_push_notification': True},
        format='json',
    )

    assert flag.status_code == 200, flag.content
    assert reject.status_code == 200, reject.content
    assert Notification.objects.count() == 0


@pytest.mark.django_db
def test_location_targeting_resolves_state_district_village_subdistrict(monkeypatch, django_user_model, admin_user, category):
    article = _article(category, admin_user)
    ts_user = django_user_model.objects.create_user(
        email='target-ts@example.com',
        password='pass12345',
        full_name='TS User',
        location_state='Telangana',
        location_district='Hyderabad',
        location_city='Hyderabad',
        location_village='Kesaram',
        location_subdistrict='Mothey',
    )
    django_user_model.objects.create_user(
        email='target-ap@example.com',
        password='pass12345',
        full_name='AP User',
        location_state='Andhra Pradesh',
        location_district='Guntur',
        location_city='Guntur',
        location_village='Other',
        location_subdistrict='Other',
    )
    monkeypatch.setattr('apps.notifications.services.NotificationService.send_notification', lambda notification: None)

    for target in ['state', 'district', 'village', 'subdistrict']:
        ids = NotificationTargetingService.resolve_user_ids(
            target, state='Telangana', district='Hyderabad',
            subdistrict='Mothey', village='Kesaram',
        )
        assert ids == [str(ts_user.pk)]
    # The legacy helper no longer advertises an unpublished article.
    assert ApprovalNotificationService.create_for_article(article=article) is None


@pytest.mark.django_db
def test_all_target_uses_all_target_type():
    target_type, target_data = NotificationTargetingService.resolve_admin_target(target_scope='all')
    assert target_type == Notification.TargetType.ALL
    assert target_data == {}

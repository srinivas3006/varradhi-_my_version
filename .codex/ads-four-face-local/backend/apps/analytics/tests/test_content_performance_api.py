from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent
from apps.articles.models import Article
from apps.categories.models import Category
from apps.ugc.models import UGCAnalytics, UserNewsSubmission
from apps.ugc.services.analytics_service import UGCAnalyticsService


def _user(django_user_model, email, *, is_admin=False):
    return django_user_model.objects.create_user(
        email=email,
        password='pass12345',
        full_name=email.split('@')[0],
        is_admin=is_admin,
    )


def _submission(user, title='Citizen video'):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description='Citizen report',
        category='local',
        language='te',
        content_type=UserNewsSubmission.ContentType.VIDEO,
        media_type=UserNewsSubmission.MediaType.VIDEO,
        location_lat=Decimal('17.385000'),
        location_lon=Decimal('78.486700'),
        status=UserNewsSubmission.Status.APPROVED,
    )


@pytest.mark.django_db
def test_ugc_event_ingestion_links_submission_and_hashes_guest(django_user_model):
    submission = _submission(_user(django_user_model, 'reporter@example.com'))

    response = APIClient().post(
        '/api/v1/analytics/events/',
        {
            'event_type': 'video_start',
            'submission_id': str(submission.id),
            'guest_id': 'device-123',
        },
        format='json',
    )

    assert response.status_code == 202, response.content
    event = AnalyticsEvent.objects.get(submission=submission)
    assert event.article_id is None
    assert event.guest_hash
    assert event.guest_hash != 'device-123'


@pytest.mark.django_db
def test_event_rejects_article_and_submission_together(django_user_model):
    user = _user(django_user_model, 'both-content@example.com')
    submission = _submission(user)
    category = Category.objects.create(name='Analytics', slug='performance-analytics')
    article = Article.objects.create(
        title='Desk story',
        slug='desk-performance-story',
        summary='Summary',
        content='Body',
        category=category,
        language='en',
        status=Article.StatusChoice.PUBLISHED,
    )

    response = APIClient().post(
        '/api/v1/analytics/events/',
        {
            'event_type': 'article_open',
            'article_id': str(article.id),
            'submission_id': str(submission.id),
            'guest_id': 'device-123',
        },
        format='json',
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_admin_content_performance_reports_ugc_reach_and_video_metrics(django_user_model):
    admin = _user(django_user_model, 'performance-admin@example.com', is_admin=True)
    reporter = _user(django_user_model, 'performance-reporter@example.com')
    viewer = _user(django_user_model, 'performance-viewer@example.com')
    submission = _submission(reporter)
    now = timezone.now()
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION,
        occurred_at=now,
        submission=submission,
        user=viewer,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=now,
        submission=submission,
        guest_hash='hashed-guest',
        dwell_seconds=40,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.VIDEO_START,
        occurred_at=now,
        submission=submission,
        guest_hash='hashed-guest',
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.VIDEO_COMPLETE,
        occurred_at=now,
        submission=submission,
        guest_hash='hashed-guest',
        dwell_seconds=75,
    )
    client = APIClient()
    client.force_authenticate(admin)

    detail = client.get(f'/admin/api/analytics/content/ugc/{submission.id}/?days=7')
    top = client.get('/admin/api/analytics/top-content/?type=ugc&days=7')
    videos = client.get('/admin/api/analytics/top-videos/?type=ugc&days=7')
    dashboard = client.get('/admin/api/analytics/performance/?days=7')

    assert detail.status_code == 200, detail.content
    metrics = detail.json()['data']['metrics']
    assert metrics['impressions'] == 1
    assert metrics['opens'] == 1
    assert metrics['unique_reach'] == {'total': 2, 'authenticated': 1, 'guests': 1}
    assert metrics['unique_viewers']['total'] == 1
    assert metrics['unique_readers']['total'] == 1
    assert metrics['video_completion_rate'] == 100.0
    assert top.json()['data'][0]['content_id'] == str(submission.id)
    assert videos.json()['data'][0]['video_watch_seconds'] == 75
    assert dashboard.json()['data']['ugc']['opens'] == 1
    assert dashboard.json()['data']['change_percent']['opens'] == 100.0


@pytest.mark.django_db
def test_ugc_snapshot_uses_recorded_events(django_user_model):
    submission = _submission(_user(django_user_model, 'snapshot-reporter@example.com'))
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION,
        occurred_at=timezone.now(),
        submission=submission,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=timezone.now(),
        submission=submission,
    )

    UGCAnalyticsService.create_snapshot()

    snapshot = UGCAnalytics.objects.get()
    assert snapshot.submission_views == 1
    assert snapshot.submission_clicks == 1

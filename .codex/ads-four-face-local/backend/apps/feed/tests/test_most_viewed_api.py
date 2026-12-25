import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent
from apps.articles.models import Article
from apps.categories.models import Category
from apps.ugc.models import UserNewsSubmission


def _article(category, title, **overrides):
    return Article.objects.create(
        title=title,
        slug=overrides.pop('slug', title.lower().replace(' ', '-')),
        summary=f'{title} summary',
        content=f'{title} body',
        category=category,
        status=overrides.pop('status', Article.StatusChoice.PUBLISHED),
        published_at=overrides.pop('published_at', timezone.now()),
        language=overrides.pop('language', 'te'),
        **overrides,
    )


def _ugc(user, title, **overrides):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile=overrides.pop('mobile', '9000000000'),
        title=title,
        description=f'{title} description',
        category='general',
        language=overrides.pop('language', 'te'),
        status=overrides.pop('status', UserNewsSubmission.Status.APPROVED),
        published_at=overrides.pop('published_at', timezone.now()),
        media_metadata=overrides.pop('media_metadata', {'publication_level': 'global'}),
        location_lat=overrides.pop('location_lat', 0),
        location_lon=overrides.pop('location_lon', 0),
        **overrides,
    )


def _open(*, article=None, submission=None, user=None, guest_hash='', occurred_at=None):
    return AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=occurred_at or timezone.now(),
        article=article,
        submission=submission,
        user=user,
        guest_hash=guest_hash,
        language=(article or submission).language,
    )


@pytest.mark.django_db
def test_most_viewed_merges_articles_and_ugc_by_unique_readers():
    cache.clear()
    category = Category.objects.create(name='General', slug='combined-most-viewed')
    reporter = get_user_model().objects.create_user(email='reporter@example.com', password='pass12345')
    viewer = get_user_model().objects.create_user(email='viewer@example.com', password='pass12345')
    article = _article(category, 'Article Story', view_count=50)
    submission = _ugc(reporter, 'Citizen Story')

    _open(article=article, guest_hash='article-reader')
    _open(submission=submission, user=viewer)
    _open(submission=submission, user=viewer)
    _open(submission=submission, guest_hash='ugc-reader')

    response = APIClient().get('/api/v1/feed/most-viewed/', {'lang': 'te'})

    assert response.status_code == 200
    data = response.json()['data']
    assert [(item['type'], item['title']) for item in data] == [
        ('ugc', 'Citizen Story'),
        ('article', 'Article Story'),
    ]
    assert data[0]['period_view_count'] == 2
    assert data[0]['view_count'] == 0
    assert data[1]['period_view_count'] == 1
    assert data[1]['view_count'] == 50


@pytest.mark.django_db
def test_most_viewed_filters_period_language_status_and_location_for_both_types():
    cache.clear()
    category = Category.objects.create(name='Local', slug='combined-local-most-viewed')
    reporter = get_user_model().objects.create_user(email='local-reporter@example.com', password='pass12345')
    global_article = _article(category, 'Global Article', coverage_level=Article.CoverageLevel.GLOBAL)
    local_article = _article(
        category,
        'Local Article',
        coverage_level=Article.CoverageLevel.DISTRICT,
        state='Telangana',
        district='Vikarabad',
    )
    global_ugc = _ugc(reporter, 'Global Citizen')
    local_ugc = _ugc(
        reporter,
        'Local Citizen',
        mobile='9000000001',
        state='Telangana',
        district='Vikarabad',
        media_metadata={'publication_level': 'district'},
    )
    rejected = _ugc(
        reporter,
        'Rejected Citizen',
        mobile='9000000002',
        status=UserNewsSubmission.Status.REJECTED,
    )
    old_time = timezone.now() - timezone.timedelta(days=2)

    _open(article=global_article, guest_hash='global-article')
    _open(article=local_article, guest_hash='local-article')
    _open(submission=global_ugc, guest_hash='global-ugc')
    _open(submission=local_ugc, guest_hash='local-ugc')
    _open(submission=rejected, guest_hash='rejected')
    _open(article=global_article, guest_hash='old-reader', occurred_at=old_time)

    client = APIClient()
    global_response = client.get('/api/v1/feed/most-viewed/', {'lang': 'te', 'period': '24h'})
    local_response = client.get('/api/v1/feed/most-viewed/', {
        'lang': 'te',
        'period': '24h',
        'state': 'Telangana',
        'district': 'Vikarabad',
    })

    assert {item['title'] for item in global_response.json()['data']} == {'Global Article', 'Global Citizen'}
    assert {item['title'] for item in local_response.json()['data']} == {
        'Global Article', 'Local Article', 'Global Citizen', 'Local Citizen',
    }


@pytest.mark.django_db
@pytest.mark.parametrize('params', [
    {'period': '30d'},
    {'limit': 'invalid'},
    {'limit': '0'},
    {'limit': '21'},
])
def test_most_viewed_rejects_invalid_parameters(params):
    response = APIClient().get('/api/v1/feed/most-viewed/', params)

    assert response.status_code == 400
    assert response.json()['errors']['code'] == 400

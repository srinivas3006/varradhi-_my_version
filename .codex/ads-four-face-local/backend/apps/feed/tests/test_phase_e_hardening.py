from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article, LiveNews
from apps.categories.models import Category
from apps.feed.services.unified_feed_service import UnifiedFeedService
from apps.ugc.models import UserNewsSubmission
from apps.ugc.services.media_service import MediaService


@pytest.fixture
def category(db):
    return Category.objects.create(slug='phase-e-feed', name='Phase E Feed')


@pytest.fixture
def user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='phase-e-feed@example.com',
        password='pass12345',
        full_name='Phase E Feed',
    )


def _article(category, title):
    return Article.objects.create(
        title=title,
        slug=title.lower().replace(' ', '-'),
        summary=f'{title} summary',
        content='content',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
    )


def _ugc(user, title):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description=f'{title} description',
        language='en',
        content_type=UserNewsSubmission.ContentType.IMAGE,
        location_lat='17.385044',
        location_lon='78.486671',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
    )


def _live(title):
    return LiveNews.objects.create(
        title=title,
        youtube_url=f'https://youtube.com/watch?v={title.lower().replace(" ", "")}',
        youtube_video_id=title.lower().replace(' ', ''),
        channel_name='Client News',
        language='en',
        is_active=True,
    )


@pytest.mark.django_db
def test_unified_feed_respects_per_source_limits(settings, category, user):
    cache.clear()
    settings.FEED_ARTICLE_LIMIT = 1
    settings.FEED_UGC_LIMIT = 1
    settings.FEED_LIVE_LIMIT = 1
    for idx in range(3):
        _article(category, f'Article {idx}')
        _ugc(user, f'UGC {idx}')
        _live(f'Live {idx}')

    items = UnifiedFeedService().get_feed(include='all', language='en')

    counts = {
        'article': len([item for item in items if item['type'] == 'article']),
        'ugc': len([item for item in items if item['type'] == 'ugc']),
        'live': len([item for item in items if item['type'] == 'live']),
    }
    assert counts == {'article': 1, 'ugc': 1, 'live': 1}


def test_unified_feed_cache_reuses_aggregated_result(monkeypatch):
    cache.clear()
    calls = {'articles': 0}
    article = SimpleNamespace(
        id='article-1',
        title='Cached Article',
        summary='summary',
        thumbnail_url='',
        published_at=timezone.now(),
        created_at=timezone.now(),
        district='',
        subdistrict='',
        village='',
        state='',
        feed_score=10,
        source_name='VARADHI News',
        slug='cached-article',
        is_breaking=False,
        is_featured=False,
        language='en',
    )

    def fake_articles(*args, **kwargs):
        calls['articles'] += 1
        return [article]

    monkeypatch.setattr('apps.feed.services.unified_feed_service.get_feed_queryset', fake_articles)

    service = UnifiedFeedService()
    first = service.get_feed(include='articles', language='en')
    second = service.get_feed(include='articles', language='en')

    assert calls['articles'] == 1
    assert first == second


@pytest.mark.django_db
def test_unified_feed_cache_invalidates_on_article_save(category):
    cache.clear()
    _article(category, 'Initial Article')
    first = APIClient().get('/api/v1/feed/?include=articles')
    assert first.status_code == 200, first.content

    _article(category, 'Invalidates Cache')
    second = APIClient().get('/api/v1/feed/?include=articles')

    assert second.status_code == 200, second.content
    titles = {item['title'] for item in second.json()['data']}
    assert 'Invalidates Cache' in titles


@pytest.mark.django_db
def test_unified_feed_observability_logs(monkeypatch, category):
    cache.clear()
    _article(category, 'Logged Article')
    events = []
    monkeypatch.setattr(
        'apps.feed.services.unified_feed_service.structured_log',
        lambda level, message, **data: events.append((message, data)),
    )

    UnifiedFeedService().get_feed(include='articles', language='en')

    messages = {message for message, data in events}
    assert {'unified_feed_aggregated', 'unified_feed_ranked'} <= messages


def test_storage_readiness_local(settings):
    settings.MEDIA_PROVIDER = 'local'

    readiness = MediaService().readiness()

    assert readiness['provider'] == 'local'
    assert readiness['supported'] is True
    assert readiness['implemented'] is True
    assert readiness['configured'] is True


def test_storage_readiness_cloudinary_placeholder(settings):
    settings.MEDIA_PROVIDER = 'cloudinary'
    settings.CLOUDINARY_URL = ''
    settings.CLOUDINARY_CLOUD_NAME = ''
    settings.CLOUDINARY_API_KEY = ''
    settings.CLOUDINARY_API_SECRET = ''

    readiness = MediaService().readiness()

    assert readiness['supported'] is True
    assert readiness['implemented'] is False
    assert readiness['configured'] is False
    assert readiness['package_available'] is False


def test_storage_readiness_s3_requires_bucket(settings):
    settings.MEDIA_PROVIDER = 's3'
    settings.AWS_STORAGE_BUCKET_NAME = ''

    readiness = MediaService().readiness()

    assert readiness['provider'] == 's3'
    assert readiness['supported'] is True
    assert readiness['implemented'] is True
    assert readiness['configured'] is False


def test_storage_readiness_s3_configured(settings):
    settings.MEDIA_PROVIDER = 's3'
    settings.AWS_STORAGE_BUCKET_NAME = 'varadhi-media'

    readiness = MediaService().readiness()

    assert readiness['provider'] == 's3'
    assert readiness['supported'] is True
    assert readiness['implemented'] is True
    assert readiness['configured'] is True


def test_storages_config_uses_modern_keys(settings):
    assert 'default' in settings.STORAGES
    assert 'staticfiles' in settings.STORAGES
    assert 'BACKEND' in settings.STORAGES['default']
    assert 'BACKEND' in settings.STORAGES['staticfiles']


@pytest.mark.django_db
def test_system_health_endpoint(settings, django_user_model):
    settings.MEDIA_PROVIDER = 'local'
    admin = django_user_model.objects.create_user(
        email='feed-phase-e-admin@example.com',
        password='pass12345',
        full_name='Feed Phase E Admin',
        is_admin=True,
    )
    client = APIClient()
    client.force_authenticate(user=admin)

    response = client.get('/api/v1/system/health/')

    assert response.status_code in {200, 503}
    data = response.json()['data']
    assert data['status'] in {'healthy', 'degraded', 'unhealthy'}
    assert {'database', 'cache', 'celery', 'storage'} <= set(data['checks'])
    assert {'environment', 'runtime', 'storage', 'cache', 'celery'} <= set(data)
    assert 'mode' in data['environment']
    assert 'django' in data['runtime']
    assert 'provider' in data['storage']
    assert 'backend' in data['cache']
    assert 'broker_configured' in data['celery']

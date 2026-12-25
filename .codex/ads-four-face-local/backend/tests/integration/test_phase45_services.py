import pytest
import requests

from django.utils import timezone

from apps.articles.models import Article, Blog, LiveNews
from apps.categories.models import Category


class RetryStub:
    def retry(self, exc=None):
        raise exc


class FakeResp:
    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'status {self.status_code}')


def _article_item(url='https://phase45.example/news', title='Phase45 News'):
    return {
        'title': title,
        'description': 'summary',
        'content': 'content',
        'urlToImage': '',
        'url': url,
        'source': {'name': 'Phase45 Source'},
        'publishedAt': '2026-05-31T10:00:00Z',
    }


@pytest.mark.django_db
def test_external_news_service_success_delegates_provider_normalization_and_persistence(monkeypatch, settings):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = True
    settings.ENABLE_NEWSAPI = True
    settings.ENABLE_GNEWS = False
    settings.NEWS_API_KEY = 'news-key'
    settings.GNEWS_API_KEY = ''
    settings.DEBUG = False
    calls = []
    monkeypatch.setattr('time.sleep', lambda seconds: None)
    monkeypatch.setattr(
        'apps.articles.providers.newsapi.fetch_top_headlines',
        lambda api_key, api_category, retryable_error_cls: {
            'provider': 'newsapi',
            'status': 'success',
            'items': [_article_item(url=f'https://phase45.example/{api_category}', title=f'{api_category} title')],
            'error': None,
            'rate_limited': False,
            'status_code': 200,
        },
    )
    monkeypatch.setattr(
        'apps.articles.services.external_news_service._persist_normalized_items',
        lambda items, category, categories_cache, db_connection_initialized=True: calls.append((items, category.slug)) or (len(items), 0, 0, len(items), 0),
    )

    from apps.articles.services.external_news_service import ExternalNewsService

    result = ExternalNewsService().run(RetryStub())

    assert result is None
    assert calls
    assert all(counted_items for counted_items, slug in calls)


def test_external_news_service_no_keys_returns_no_api_keys(settings, monkeypatch):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = True
    settings.ENABLE_NEWSAPI = True
    settings.ENABLE_GNEWS = True
    settings.NEWS_API_KEY = ''
    settings.GNEWS_API_KEY = ''
    settings.DEBUG = False
    monkeypatch.delenv('NEWS_API_KEY', raising=False)
    monkeypatch.delenv('GNEWS_API_KEY', raising=False)

    from apps.articles.services.external_news_service import ExternalNewsService

    result = ExternalNewsService().run(RetryStub())

    assert result['status'] == 'no_api_keys'


@pytest.mark.django_db
def test_rss_ingestion_service_success_delegates_fetch_and_persist(monkeypatch, settings):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_RSS = True
    logs = []
    monkeypatch.setattr(
        'apps.articles.providers.rss.fetch_regional_feeds',
        lambda feeds, max_feeds, max_items_per_feed, timeout: {
            'provider': 'rss',
            'status': 'success',
            'items': [_article_item()],
            'stats': {'feeds_processed': 1, 'items_seen': 1},
        },
    )
    monkeypatch.setattr(
        'apps.articles.services.rss_ingestion_service._persist_normalized_items',
        lambda items, default_category=None, categories_cache=None, mark_regional=True, db_connection_initialized=True: logs.append(items) or (1, 0, 0, 1, 0),
    )

    from apps.articles.services.rss_ingestion_service import RSSIngestionService

    result = RSSIngestionService().run(RetryStub())

    assert result['status'] == 'success'
    assert result['fetched'] == 1
    assert logs and logs[0][0]['title'] == 'Phase45 News'


def test_rss_ingestion_service_no_items_returns_no_items(monkeypatch, settings):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_RSS = True
    monkeypatch.setattr(
        'apps.articles.providers.rss.fetch_regional_feeds',
        lambda feeds, max_feeds, max_items_per_feed, timeout: {
            'provider': 'rss',
            'status': 'success',
            'items': [],
            'stats': {'feeds_processed': 0, 'items_seen': 0},
        },
    )

    from apps.articles.services.rss_ingestion_service import RSSIngestionService

    result = RSSIngestionService().run(RetryStub())

    assert result['status'] == 'no_items'


@pytest.mark.django_db
def test_livenews_service_success_persists_live_item(monkeypatch, settings):
    settings.YOUTUBE_API_KEY = ''
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'name': 'Phase45 Channel', 'channel_id': 'phase45_channel'}],
    )

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if params.get('channelId') == 'phase45_channel':
            return FakeResp(json_data={'items': [{
                'id': {'videoId': 'phase45_live'},
                'snippet': {
                    'title': 'LIVE Phase45',
                    'description': 'desc',
                    'channelTitle': 'Phase45 Channel',
                    'publishedAt': timezone.now().isoformat(),
                    'thumbnails': {'high': {'url': 'https://img.example/live.jpg'}},
                },
            }]})
        return FakeResp(json_data={'items': []})

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.services.livenews_service import LiveNewsService

    result = LiveNewsService().run(RetryStub())

    assert result['status'] == 'success'
    assert LiveNews.objects.filter(youtube_video_id='phase45_live', is_active=True).exists()


def test_livenews_service_no_api_key_skips_when_no_channel_items(monkeypatch, settings):
    settings.YOUTUBE_API_KEY = ''
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)
    monkeypatch.setattr('apps.articles.youtube_sources.YOUTUBE_CHANNELS', [])

    from apps.articles.services.livenews_service import LiveNewsService

    result = LiveNewsService().run(RetryStub())

    assert result['status'] == 'skipped'


@pytest.mark.django_db
def test_publishing_service_publishes_due_article_and_blog():
    cat = Category.objects.create(slug='phase45-publishing', name='Phase45 Publishing')
    due = timezone.now() - timezone.timedelta(minutes=5)
    article = Article.objects.create(
        title='Phase45 Scheduled Article',
        slug='phase45-scheduled-article',
        content='article',
        category=cat,
        status=Article.StatusChoice.SCHEDULED,
        scheduled_at=due,
        language='en',
    )
    blog = Blog.objects.create(
        title='Phase45 Scheduled Blog',
        slug='phase45-scheduled-blog',
        content='blog',
        category=cat,
        is_published=False,
        scheduled_at=due,
    )

    from apps.articles.services.publishing_service import PublishingService

    result = PublishingService().run(RetryStub())

    article.refresh_from_db()
    blog.refresh_from_db()
    assert result is None
    assert article.status == Article.StatusChoice.PUBLISHED
    assert blog.is_published is True

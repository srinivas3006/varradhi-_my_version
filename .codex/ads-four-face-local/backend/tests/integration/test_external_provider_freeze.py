import pytest


class RetryStub:
    def retry(self, exc=None):
        raise exc


def test_external_news_disabled_short_circuits(settings, monkeypatch):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = False
    settings.ENABLE_NEWSAPI = True
    settings.ENABLE_GNEWS = True

    monkeypatch.setattr(
        'apps.articles.providers.newsapi.fetch_top_headlines',
        lambda *args, **kwargs: pytest.fail('NewsAPI provider should not be called'),
    )

    from apps.articles.services.external_news_service import ExternalNewsService

    result = ExternalNewsService().run(RetryStub())

    assert result == {'status': 'disabled', 'reason': 'external_news_disabled'}


def test_newsapi_disabled_does_not_call_newsapi(settings, monkeypatch):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = True
    settings.ENABLE_NEWSAPI = False
    settings.ENABLE_GNEWS = True
    settings.NEWS_API_KEY = 'news-key'
    settings.GNEWS_API_KEY = ''
    settings.DEBUG = False

    monkeypatch.setattr(
        'apps.articles.providers.newsapi.fetch_top_headlines',
        lambda *args, **kwargs: pytest.fail('NewsAPI provider should not be called'),
    )
    monkeypatch.delenv('GNEWS_API_KEY', raising=False)

    from apps.articles.services.external_news_service import ExternalNewsService

    result = ExternalNewsService().run(RetryStub())

    assert result['status'] == 'no_api_keys'


def test_gnews_disabled_does_not_call_gnews(settings, monkeypatch):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = True
    settings.ENABLE_NEWSAPI = True
    settings.ENABLE_GNEWS = False
    settings.NEWS_API_KEY = ''
    settings.GNEWS_API_KEY = 'gnews-key'
    settings.DEBUG = False

    monkeypatch.setattr(
        'apps.articles.providers.gnews.fetch_top_headlines',
        lambda *args, **kwargs: pytest.fail('GNews provider should not be called'),
    )
    monkeypatch.delenv('NEWS_API_KEY', raising=False)

    from apps.articles.services.external_news_service import ExternalNewsService

    result = ExternalNewsService().run(RetryStub())

    assert result['status'] == 'no_api_keys'


def test_all_external_providers_disabled(settings):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = True
    settings.ENABLE_NEWSAPI = False
    settings.ENABLE_GNEWS = False

    from apps.articles.services.external_news_service import ExternalNewsService

    result = ExternalNewsService().run(RetryStub())

    assert result == {'status': 'disabled', 'reason': 'external_providers_disabled'}


def test_rss_disabled_short_circuits(settings, monkeypatch):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_RSS = False

    monkeypatch.setattr(
        'apps.articles.providers.rss.fetch_regional_feeds',
        lambda *args, **kwargs: pytest.fail('RSS provider should not be called'),
    )

    from apps.articles.services.rss_ingestion_service import RSSIngestionService

    result = RSSIngestionService().run(RetryStub())

    assert result == {'status': 'disabled', 'reason': 'external_rss_disabled'}


def test_external_news_task_returns_safe_disabled_payload(settings):
    settings.ENABLE_LEGACY_INGESTION = True
    settings.ENABLE_EXTERNAL_NEWS = False

    from apps.articles.tasks import fetch_external_news

    result = fetch_external_news.run()

    assert result == {'status': 'disabled', 'reason': 'external_news_disabled'}


@pytest.mark.django_db
def test_youtube_live_news_unaffected_by_external_freeze(monkeypatch, settings):
    settings.ENABLE_LEGACY_INGESTION = False
    settings.ENABLE_EXTERNAL_NEWS = False
    settings.ENABLE_EXTERNAL_RSS = False
    settings.YOUTUBE_API_KEY = ''
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'name': 'Freeze Channel', 'channel_id': 'freeze_channel'}],
    )

    def fake_get(url, params=None, timeout=None, **kwargs):
        return type('Resp', (), {
            'json': lambda self: {'items': [{
                'id': {'videoId': 'freeze_live'},
                'snippet': {
                    'title': 'LIVE Freeze',
                    'description': 'desc',
                    'channelTitle': 'Freeze Channel',
                    'publishedAt': '2026-06-02T00:00:00Z',
                    'thumbnails': {'high': {'url': 'https://img.example/freeze.jpg'}},
                },
            }]},
            'raise_for_status': lambda self: None,
        })()

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.models import LiveNews
    from apps.articles.services.livenews_service import LiveNewsService

    result = LiveNewsService().run(RetryStub())

    assert result['status'] == 'success'
    assert LiveNews.objects.filter(youtube_video_id='freeze_live').exists()

import pytest


def test_resolve_video_snippet_live_flag():
    from apps.articles.services import resolve_youtube_live_status

    video_item = {'snippet': {'liveBroadcastContent': 'live'}}
    res = resolve_youtube_live_status(video_item=video_item)
    assert res['is_live'] is True
    assert res['viewer_count'] is None


def test_resolve_live_streaming_details_viewers():
    from apps.articles.services import resolve_youtube_live_status

    video_item = {'liveStreamingDetails': {'concurrentViewers': '123'}, 'snippet': {}}
    res = resolve_youtube_live_status(video_item=video_item)
    assert res['is_live'] is True
    assert res['viewer_count'] == 123


def test_resolve_search_item_live_flag():
    from apps.articles.services import resolve_youtube_live_status

    search_item = {'snippet': {'liveBroadcastContent': 'live'}}
    res = resolve_youtube_live_status(search_item=search_item)
    assert res['is_live'] is True


def test_resolve_title_heuristic_live():
    from apps.articles.services import resolve_youtube_live_status

    title = '🔴LIVE : TV9 Telugu Live'
    res = resolve_youtube_live_status(title=title)
    assert res['is_live'] is True


def test_resolve_non_live_video():
    from apps.articles.services import resolve_youtube_live_status

    # explicit non-live snippet
    video_item = {'snippet': {'liveBroadcastContent': 'none'}}
    res = resolve_youtube_live_status(video_item=video_item, title='Some clip')
    assert res['is_live'] is False


def test_services_export_importable():
    # Protect services __init__ export surface
    from apps.articles.services import resolve_youtube_live_status as fn

    assert callable(fn)


def test_http_client_importable():
    # Canonical http client import surface (no network calls)
    from apps.articles.http_client import get as http_get

    assert callable(http_get)


def test_tasks_imports():
    # Import task entrypoints to detect import-time regressions
    from apps.articles.tasks import (
        fetch_live_news,
        fetch_latest_news_videos,
        fetch_youtube_shorts,
    )

    assert callable(fetch_live_news)
    assert callable(fetch_latest_news_videos)
    assert callable(fetch_youtube_shorts)


@pytest.mark.django_db
def test_persistence_sets_is_live():
    # Optional: simulate persistence update flow without external API
    from apps.articles.services import resolve_youtube_live_status
    from apps.articles.models import NewsVideo

    nv = NewsVideo.objects.create(
        title='Test',
        youtube_video_id='vtest1234567',
        youtube_url='https://www.youtube.com/watch?v=vtest1234567',
    )

    video_item = {'liveStreamingDetails': {'concurrentViewers': '77'}, 'snippet': {'liveBroadcastContent': 'live'}}
    res = resolve_youtube_live_status(video_item=video_item)
    assert res['is_live'] is True

    nv.is_live = bool(res['is_live'])
    nv.concurrent_viewers = res['viewer_count'] or 0
    nv.save()
    nv.refresh_from_db()

    assert nv.is_live is True
    assert nv.concurrent_viewers == 77


@pytest.mark.django_db
def test_live_poll_empty_result_deletes_old_live_rows_without_non_live_fallback(settings, monkeypatch):
    from apps.articles.models import LiveNews
    from apps.articles.services.livenews_service import LiveNewsService
    import apps.articles.services.livenews_service as livenews_service
    import apps.articles.providers.youtube as youtube_provider

    settings.YOUTUBE_API_KEY = 'test-key'
    settings.YOUTUBE_FEED_MODE = 'trusted_channels'
    monkeypatch.setattr(
        livenews_service,
        'configured_youtube_channels',
        lambda settings_obj, channels: [{'name': 'Test Channel', 'channel_id': 'UCtest123'}],
    )
    monkeypatch.setattr(
        youtube_provider,
        'search_live_video_for_channel',
        lambda channel_id, api_key: {'status': 'success', 'items': []},
    )

    def fake_search_youtube(params, **kwargs):
        assert params.get('eventType') == 'live'
        return {'status': 'success', 'items': []}

    monkeypatch.setattr(youtube_provider, 'search_youtube', fake_search_youtube)
    LiveNews.objects.create(
        title='Ended live stream',
        youtube_url='https://youtube.com/watch?v=endedlive01',
        youtube_video_id='endedlive01',
        is_active=True,
    )

    result = LiveNewsService().run(task_self=None)

    assert result['status'] == 'no_items'
    assert result['stale_deleted'] == 1
    assert LiveNews.objects.count() == 0

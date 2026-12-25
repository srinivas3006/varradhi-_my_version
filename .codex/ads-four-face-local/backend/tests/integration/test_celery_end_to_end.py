import os
import pytest


@pytest.mark.django_db
def test_fetch_live_news_creates_livenews(monkeypatch, settings):
    """Run `fetch_live_news` task in eager mode and assert LiveNews persisted."""
    from apps.articles.tasks import fetch_live_news
    from apps.articles.youtube_sources import YOUTUBE_CHANNELS
    from apps.articles.models import LiveNews

    # Reduce channels to a deterministic single channel for test
    monkeypatch.setattr('apps.articles.youtube_sources.YOUTUBE_CHANNELS', [{'channel_id': 'TESTCHAN', 'name': 'CI Test'}], raising=False)

    # Ensure settings have an API key so task proceeds (we mock external calls)
    settings.YOUTUBE_API_KEY = 'ci_key'

    # Mock true live helper to return a video id
    def fake_search_live(channel_id, api_key=None, **kwargs):
        return {
            'provider': 'youtube',
            'status': 'success',
            'items': [{'id': {'videoId': 'ci_vid_abc'}, 'snippet': {'title': 'CI Live', 'liveBroadcastContent': 'live', 'thumbnails': {}}}],
            'error': None,
            'rate_limited': False,
        }

    monkeypatch.setattr('apps.articles.providers.youtube.search_live_video_for_channel', fake_search_live, raising=False)

    # Mock fetch_youtube_video_snippet to return snippet details
    def fake_fetch_snippet(video_id, api_key=None, parts=None):
        return {'id': video_id, 'snippet': {'title': 'CI Live', 'channelTitle': 'CI Test', 'thumbnails': {}}, 'liveStreamingDetails': {'concurrentViewers': '10'}}

    monkeypatch.setattr('apps.articles.services.fetch_youtube_video_snippet', fake_fetch_snippet, raising=False)

    # Run task via delay() (eager mode in CI settings)
    res = fetch_live_news.delay()
    # After task completes, check LiveNews was created
    assert LiveNews.objects.filter(youtube_video_id='ci_vid_abc').exists()


@pytest.mark.django_db
def test_fetch_youtube_shorts_creates_newsvideo(monkeypatch, settings):
    from apps.articles.tasks import fetch_youtube_shorts
    from apps.articles.youtube_sources import YOUTUBE_CHANNELS
    from apps.articles.models import NewsVideo

    # Single deterministic channel
    monkeypatch.setattr('apps.articles.youtube_sources.YOUTUBE_CHANNELS', [{'channel_id': 'TESTCHAN', 'name': 'CI Test'}], raising=False)
    settings.YOUTUBE_API_KEY = 'ci_key'

    # Mock http_get to return a search response and then a videos response
    def fake_http_get(url, params=None, timeout=10, **kwargs):
        if 'search' in url:
            return type('R', (), {'json': lambda self: {'items': [{'id': {'videoId': 'short1'}, 'snippet': {'title': 'Shorts #shorts', 'description': '', 'thumbnails': {'high': {'url': ''}}, 'publishedAt': '2026-05-28T00:00:00Z', 'channelTitle': 'CI Test'}}]}, 'raise_for_status': lambda self: None})()
        if 'videos' in url:
            return type('R', (), {'json': lambda self: {'items': [{'id': 'short1', 'contentDetails': {'duration': 'PT0M30S'}, 'statistics': {'viewCount': '100'}, 'liveStreamingDetails': {}}]}, 'raise_for_status': lambda self: None})()
        return type('R', (), {'json': lambda self: {}, 'raise_for_status': lambda self: None})()

    monkeypatch.setattr('apps.articles.http_client.get', fake_http_get, raising=False)

    # Run task
    res = fetch_youtube_shorts.delay()
    # Assert NewsVideo created
    assert NewsVideo.objects.filter(youtube_video_id='short1').exists()

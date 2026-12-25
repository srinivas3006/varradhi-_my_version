import pytest
import types
import requests

from django.core.cache import cache
from django.utils import timezone

from apps.articles import youtube_sources


class FakeResp:
    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code and self.status_code >= 400:
            raise requests.HTTPError(f'status {self.status_code}')


@pytest.mark.django_db
def test_cooldown_only_preserves_active(monkeypatch):
    from apps.articles.models import LiveNews
    # Prepare: create some active LiveNews rows
    existing = []
    for i in range(3):
        obj = LiveNews.objects.create(
            youtube_video_id=f'existing{i}',
            youtube_url=f'https://www.youtube.com/watch?v=exist{i}',
            title=f'Existing {i}',
            channel_name='TV9 Telugu',
            thumbnail_url='https://img.jpg',
            description='old',
            is_active=True,
            autoplay=False,
            sort_order=10,
        )
        existing.append(obj)

    # Capture structured logs
    logs = []

    def fake_structured_log(level, key, **kwargs):
        logs.append((level, key, kwargs))

    monkeypatch.setattr('apps.core.utils.logging.structured_log', fake_structured_log)

    # Mock http_get to always return a cooldown response (403 with quota text)
    def fake_get(url, params=None, timeout=None, **kwargs):
        return FakeResp(status_code=403, json_data={}, text='Quota exceeded')

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    # Execute
    from apps.articles.tasks import fetch_live_news

    res = fetch_live_news()

    assert res.get('status') == 'cooldown_preserved'
    assert res.get('active_count') == 3
    # ensure structured logs include cooldown mode and active preserved
    keys = [k for (_, k, _) in logs]
    assert 'LIVE_NEWS_COOLDOWN_MODE' in keys or 'LIVE_NEWS_ACTIVE_PRESERVED' in keys

    # ensure existing rows remain active (no stale cleanup)
    assert LiveNews.objects.filter(is_active=True).count() >= 3


@pytest.mark.django_db
def test_successful_no_live_response_deletes_old_live_rows(monkeypatch, settings):
    from apps.articles.models import LiveNews

    stale = LiveNews.objects.create(
        youtube_video_id='ended_live_1',
        youtube_url='https://www.youtube.com/watch?v=ended_live_1',
        title='Ended Live',
        channel_name='Client News',
        thumbnail_url='https://img.example/ended.jpg',
        description='old live',
        is_active=True,
        autoplay=False,
        sort_order=10,
    )
    settings.YOUTUBE_API_KEY = 'key'
    settings.YOUTUBE_FEED_MODE = 'client_only'
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'channel_id': 'CLIENT_CHAN', 'name': 'Client News'}],
        raising=False,
    )

    def fake_get(url, params=None, timeout=None, **kwargs):
        return FakeResp(status_code=200, json_data={'items': []}, text='')

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.tasks import fetch_live_news

    result = fetch_live_news()

    assert result['status'] == 'no_items'
    assert result['stale_deleted'] == 1
    assert not LiveNews.objects.filter(id=stale.id).exists()


@pytest.mark.django_db
def test_normal_success_creates_entries(monkeypatch):
    from apps.articles.models import LiveNews
    # Clear any existing
    LiveNews.objects.all().delete()

    logs = []

    def fake_structured_log(level, key, **kwargs):
        logs.append((level, key, kwargs))

    monkeypatch.setattr('apps.core.utils.logging.structured_log', fake_structured_log)

    # Map channelIds -> single-item live response
    channel_map = {ch['channel_id']: ch['name'] for ch in youtube_sources.YOUTUBE_CHANNELS}

    def fake_get(url, params=None, timeout=None, **kwargs):
        # If channelId present, return a live item for that channel
        ch_id = (params or {}).get('channelId')
        if ch_id and ch_id in channel_map:
            item = {
                'id': {'videoId': f'vid_{ch_id}'},
                'snippet': {
                    'title': f'LIVE from {channel_map[ch_id]}',
                    'channelTitle': channel_map[ch_id],
                    'publishedAt': timezone.now().isoformat(),
                    'thumbnails': {'high': {'url': f'https://img/{ch_id}.jpg'}}
                }
            }
            return FakeResp(status_code=200, json_data={'items': [item]}, text='')
        # Fallback generic search: return empty
        return FakeResp(status_code=200, json_data={'items': []}, text='')

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.tasks import fetch_live_news

    res = fetch_live_news()
    assert res.get('status') == 'success'
    assert res.get('created', 0) > 0

    # verify active LiveNews created and titles contain LIVE
    active = LiveNews.objects.filter(is_active=True)
    assert active.exists()
    assert all('LIVE' in x.title.upper() for x in active)


@pytest.mark.django_db
def test_genuine_no_results_allows_generic(monkeypatch):
    # Clear and prepare
    from apps.articles.models import LiveNews
    LiveNews.objects.all().delete()
    logs = []

    def fake_structured_log(level, key, **kwargs):
        logs.append((level, key, kwargs))

    monkeypatch.setattr('apps.core.utils.logging.structured_log', fake_structured_log)

    # Channel polling returns empty; generic search returns items matching allowed channels
    channel_map = {ch['channel_id']: ch['name'] for ch in youtube_sources.YOUTUBE_CHANNELS}
    allowed_ids = list(channel_map.keys())

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if 'channelId' in params:
            # channel polling: empty
            return FakeResp(status_code=200, json_data={'items': []}, text='')
        if 'q' in params:
            # generic search: return an item for first allowed id
            cid = allowed_ids[0]
            item = {
                'id': {'videoId': f'generic_vid_{cid}'},
                'snippet': {
                    'title': f'LIVE generic {channel_map[cid]}',
                    'channelTitle': channel_map[cid],
                    'channelId': cid,
                    'publishedAt': timezone.now().isoformat(),
                    'thumbnails': {'high': {'url': f'https://img/generic_{cid}.jpg'}}
                }
            }
            return FakeResp(status_code=200, json_data={'items': [item]}, text='')
        return FakeResp(status_code=200, json_data={'items': []}, text='')

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.tasks import fetch_live_news

    res = fetch_live_news()
    assert res.get('status') == 'success'
    assert res.get('created', 0) > 0


@pytest.mark.django_db
def test_mixed_cooldown_and_success(monkeypatch):
    # Mixed: some channels cooldown, some succeed
    from apps.articles.models import LiveNews
    LiveNews.objects.all().delete()
    logs = []

    def fake_structured_log(level, key, **kwargs):
        logs.append((level, key, kwargs))

    monkeypatch.setattr('apps.core.utils.logging.structured_log', fake_structured_log)

    channels = youtube_sources.YOUTUBE_CHANNELS
    # Simulate first half cooldown, second half success
    half = max(1, len(channels) // 2)
    success_ids = [ch['channel_id'] for ch in channels[half:]]
    channel_map = {ch['channel_id']: ch['name'] for ch in channels}

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        cid = params.get('channelId')
        if cid:
            if cid in success_ids:
                item = {
                    'id': {'videoId': f'mixed_vid_{cid}'},
                    'snippet': {
                        'title': f'LIVE mixed {channel_map[cid]}',
                        'channelTitle': channel_map[cid],
                        'publishedAt': timezone.now().isoformat(),
                        'thumbnails': {'high': {'url': f'https://img/mixed_{cid}.jpg'}}
                    }
                }
                return FakeResp(status_code=200, json_data={'items': [item]}, text='')
            else:
                return FakeResp(status_code=403, json_data={}, text='Quota exceeded')
        return FakeResp(status_code=200, json_data={'items': []}, text='')

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.tasks import fetch_live_news

    res = fetch_live_news()
    # Should NOT be cooldown_preserved, should run normal pipeline
    assert res.get('status') == 'success'
    assert res.get('created', 0) > 0

    # Ensure active rows exist and are created for successful channels
    active = LiveNews.objects.filter(is_active=True)
    assert active.exists()


@pytest.mark.django_db
def test_live_cooldown_does_not_block_latest_videos_same_channel(monkeypatch, settings):
    from apps.articles import http_client
    from apps.articles.models import LiveNews, NewsVideo
    from apps.articles.tasks import fetch_latest_news_videos, fetch_live_news

    cache.clear()
    LiveNews.objects.all().delete()
    NewsVideo.objects.all().delete()
    settings.YOUTUBE_API_KEY = 'key'
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = False
    settings.YOUTUBE_FEED_MODE = ''
    settings.YOUTUBE_CHANNEL_COOLDOWN_SECONDS = 30
    channel_id = 'SCOPED_CHAN'
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'channel_id': channel_id, 'name': 'Scoped Channel'}],
        raising=False,
    )

    calls = []

    class FakeSession:
        def get(self, url, params=None, timeout=None, **kwargs):
            params = params or {}
            calls.append({'url': url, 'params': dict(params)})
            if 'youtube/v3/search' in url and params.get('eventType') == 'live':
                return FakeResp(json_data={'items': [{
                    'id': {'videoId': 'live_scoped_1'},
                    'snippet': {
                        'title': 'Scoped Live',
                        'channelTitle': 'Scoped Channel',
                        'publishedAt': timezone.now().isoformat(),
                        'liveBroadcastContent': 'live',
                        'thumbnails': {'high': {'url': 'https://img.example/live.jpg'}},
                    },
                }]})
            if 'youtube/v3/search' in url and params.get('channelId') == channel_id:
                return FakeResp(json_data={'items': [{
                    'id': {'videoId': 'latest_scoped_1'},
                    'snippet': {
                        'title': 'Scoped Latest',
                        'description': 'latest desc',
                        'channelTitle': 'Scoped Channel',
                        'publishedAt': timezone.now().isoformat(),
                        'thumbnails': {'high': {'url': 'https://img.example/latest.jpg'}},
                    },
                }]})
            if 'youtube/v3/videos' in url:
                return FakeResp(json_data={'items': [{
                    'id': 'latest_scoped_1',
                    'statistics': {'viewCount': '123', 'likeCount': '7'},
                    'contentDetails': {'duration': 'PT2M30S'},
                    'liveStreamingDetails': {},
                }]})
            return FakeResp(json_data={'items': []})

    monkeypatch.setattr(http_client, '_SESSION', FakeSession())

    live_result = fetch_live_news()
    latest_result = fetch_latest_news_videos()

    assert live_result['status'] == 'success'
    assert latest_result['status'] == 'success'
    assert LiveNews.objects.filter(youtube_video_id='live_scoped_1').exists()
    assert NewsVideo.objects.filter(youtube_video_id='latest_scoped_1').exists()
    assert cache.get(f'youtube:last_poll:live:{channel_id}')
    assert cache.get(f'youtube:last_poll:latest_videos:{channel_id}')
    assert any(call['params'].get('eventType') == 'live' for call in calls)


def test_same_youtube_scope_still_enforces_cooldown(monkeypatch, settings):
    from apps.articles import http_client
    from requests.exceptions import RequestException

    cache.clear()
    settings.YOUTUBE_CHANNEL_COOLDOWN_SECONDS = 30
    channel_id = 'SAME_SCOPE_CHAN'

    class FakeSession:
        def get(self, url, params=None, timeout=None, **kwargs):
            return FakeResp(json_data={'items': []})

    monkeypatch.setattr(http_client, '_SESSION', FakeSession())

    http_client.get(
        'https://www.googleapis.com/youtube/v3/search',
        params={'part': 'snippet', 'channelId': channel_id, 'key': 'key'},
        youtube_scope='same_scope',
    )
    with pytest.raises(RequestException, match='YouTube channel cooldown active'):
        http_client.get(
            'https://www.googleapis.com/youtube/v3/search',
            params={'part': 'snippet', 'channelId': channel_id, 'key': 'key'},
            youtube_scope='same_scope',
        )


def test_youtube_403_quota_sets_global_suspend(monkeypatch, settings):
    from apps.articles import http_client
    from apps.articles.youtube_quota import GLOBAL_SUSPEND_KEY
    from requests.exceptions import RequestException

    cache.clear()
    settings.YOUTUBE_GLOBAL_SUSPEND_SECONDS = 1800
    settings.YOUTUBE_RETRY_AFTER_MAX_SECONDS = 3600

    class FakeSession:
        def get(self, url, params=None, timeout=None, **kwargs):
            response = FakeResp(
                status_code=403,
                json_data={'error': {'errors': [{'reason': 'quotaExceeded'}]}},
                text='{"error":{"errors":[{"reason":"quotaExceeded"}]}}',
            )
            response.headers = {}
            return response

    monkeypatch.setattr(http_client, '_SESSION', FakeSession())

    with pytest.raises(RequestException, match='quota/rate limit'):
        http_client.get(
            'https://www.googleapis.com/youtube/v3/search',
            params={'part': 'snippet', 'channelId': 'QUOTA_CHAN', 'key': 'key'},
            youtube_scope='live',
        )

    assert cache.get(GLOBAL_SUSPEND_KEY)


def test_youtube_provider_returns_cooldown_for_global_suspend(monkeypatch, settings):
    from requests.exceptions import RequestException

    settings.YOUTUBE_FEED_MODE = 'client_only'
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'

    def blocked_get(*args, **kwargs):
        raise RequestException('YouTube global suspend active')

    monkeypatch.setattr('apps.articles.http_client.get', blocked_get)

    from apps.articles.providers.youtube import search_live_video_for_channel

    result = search_live_video_for_channel('CLIENT_CHAN', 'key')

    assert result['status'] == 'cooldown'
    assert result['rate_limited'] is True


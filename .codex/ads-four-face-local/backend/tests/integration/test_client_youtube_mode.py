import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.articles.models import LiveNews


class RetryStub:
    def retry(self, exc=None):
        raise exc


def _admin_client():
    user = get_user_model().objects.create_user(
        email='youtube-admin@example.com',
        password='pass12345',
        full_name='YouTube Admin',
        is_admin=True,
        is_staff=True,
    )
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def test_client_channel_mode_enabled(settings):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'

    assert settings.ENABLE_CLIENT_YOUTUBE_ONLY is True
    assert settings.CLIENT_YOUTUBE_CHANNEL_ID == 'CLIENT_CHAN'


def test_generic_search_blocked(settings):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'

    from apps.articles.providers.youtube import search_youtube

    result = search_youtube({'part': 'snippet', 'q': 'generic news', 'type': 'video', 'key': 'key'})

    assert result['status'] == 'disabled'
    assert result['error'] == 'generic_youtube_search_disabled'


def test_configured_channel_allowed(settings, monkeypatch):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'

    calls = []

    def fake_get(url, params=None, timeout=None, **kwargs):
        calls.append(params)
        return type('Resp', (), {
            'status_code': 200,
            'text': '',
            'json': lambda self: {'items': [{'id': {'videoId': 'client_live'}, 'snippet': {'channelId': 'CLIENT_CHAN'}}]},
            'raise_for_status': lambda self: None,
        })()

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.providers.youtube import search_live_video_for_channel

    result = search_live_video_for_channel('CLIENT_CHAN', 'key')

    assert result['status'] == 'success'
    assert calls[0]['channelId'] == 'CLIENT_CHAN'


def test_mismatched_channel_blocked(settings):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'

    from apps.articles.providers.youtube import search_live_video_for_channel

    result = search_live_video_for_channel('OTHER_CHAN', 'key')

    assert result['status'] == 'disabled'
    assert result['error'] == 'client_youtube_only'


@pytest.mark.django_db
def test_channel_info_endpoint(settings):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'
    LiveNews.objects.create(
        title='Client Live',
        youtube_url='https://youtube.com/watch?v=client_live',
        youtube_video_id='client_live',
        channel_name='Client News',
        is_active=True,
    )

    response = _admin_client().get('/api/v1/live/channel-info/')

    assert response.status_code == 200
    data = response.json()['data']
    assert data['channel_id'] == 'CLIENT_CHAN'
    assert data['channel_name'] == 'Client News'
    assert data['enabled'] is True
    assert data['active_live_count'] == 1
    assert data['last_poll'] is not None


@pytest.mark.django_db
def test_live_polling_uses_configured_channel(settings, monkeypatch):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'
    settings.YOUTUBE_API_KEY = 'key'
    seen_channels = []

    def fake_search(channel_id, api_key=None, **kwargs):
        seen_channels.append(channel_id)
        return {
            'provider': 'youtube',
            'status': 'success',
            'items': [{
                'id': {'videoId': 'client_poll_live'},
                'snippet': {
                    'title': 'Client Channel Live',
                    'description': 'desc',
                    'channelTitle': 'Client News',
                    'publishedAt': '2026-06-02T00:00:00Z',
                    'thumbnails': {'high': {'url': 'https://img.example/client.jpg'}},
                    'liveBroadcastContent': 'live',
                },
            }],
            'error': None,
            'rate_limited': False,
        }

    monkeypatch.setattr('apps.articles.providers.youtube.search_live_video_for_channel', fake_search)

    from apps.articles.services.livenews_service import LiveNewsService

    result = LiveNewsService().run(RetryStub())

    assert result['status'] == 'success'
    assert seen_channels == ['CLIENT_CHAN']
    assert LiveNews.objects.filter(youtube_video_id='client_poll_live', channel_name='Client News').exists()


@pytest.mark.django_db
@pytest.mark.parametrize('method_name', ['run_youtube_shorts', 'run_latest_news_videos', 'run_trending_videos'])
def test_video_tasks_use_only_configured_channel(settings, monkeypatch, method_name):
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = True
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'
    settings.YOUTUBE_API_KEY = 'key'
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [
            {'name': 'Client News', 'channel_id': 'CLIENT_CHAN'},
            {'name': 'Legacy Channel', 'channel_id': 'LEGACY_CHAN'},
        ],
        raising=False,
    )
    seen_channels = []

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if 'search' in url:
            seen_channels.append(params.get('channelId'))
        return type('Resp', (), {
            'json': lambda self: {'items': []},
            'raise_for_status': lambda self: None,
        })()

    monkeypatch.setattr('apps.articles.http_client.get', fake_get, raising=False)

    from apps.articles.services.video_task_service import VideoTaskService

    result = getattr(VideoTaskService(), method_name)(RetryStub())

    assert result['status'] == 'success'
    assert seen_channels == ['CLIENT_CHAN']


@pytest.mark.django_db
@pytest.mark.parametrize('method_name', ['run_youtube_shorts', 'run_latest_news_videos', 'run_trending_videos'])
def test_video_tasks_respect_global_fetch_limit(settings, monkeypatch, method_name):
    settings.YOUTUBE_FEED_MODE = 'trusted_channels'
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = False
    settings.YOUTUBE_API_KEY = 'key'
    settings.YOUTUBE_VIDEO_FETCH_LIMIT = 1
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [
            {'name': 'Channel One', 'channel_id': 'CHAN1'},
            {'name': 'Channel Two', 'channel_id': 'CHAN2'},
            {'name': 'Channel Three', 'channel_id': 'CHAN3'},
        ],
        raising=False,
    )
    seen_searches = []

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if 'youtube/v3/search' in url:
            seen_searches.append((params.get('channelId'), params.get('maxResults')))
            channel_id = params.get('channelId')
            return type('Resp', (), {
                'json': lambda self: {'items': [{
                    'id': {'videoId': f'{channel_id}_vid'},
                    'snippet': {
                        'title': 'Latest short #shorts',
                        'description': 'news update #shorts',
                        'thumbnails': {'high': {'url': 'https://img.example.com/thumb.jpg'}},
                        'publishedAt': '2026-07-11T00:00:00Z',
                        'channelTitle': channel_id,
                    },
                }]},
                'raise_for_status': lambda self: None,
            })()
        if 'youtube/v3/videos' in url:
            video_id = (params.get('id') or '').split(',')[0]
            return type('Resp', (), {
                'json': lambda self: {'items': [{
                    'id': video_id,
                    'statistics': {'viewCount': '100', 'likeCount': '5'},
                    'contentDetails': {'duration': 'PT30S'},
                    'liveStreamingDetails': {},
                }]},
                'raise_for_status': lambda self: None,
            })()
        return type('Resp', (), {
            'content': b'',
            'raise_for_status': lambda self: None,
        })()

    monkeypatch.setattr('apps.articles.http_client.get', fake_get, raising=False)

    from apps.articles.services.video_task_service import VideoTaskService

    result = getattr(VideoTaskService(), method_name)(RetryStub())

    assert result['status'] == 'success'
    assert seen_searches == [('CHAN1', 1)]


def test_disabled_youtube_mode_short_circuits_tasks(settings, monkeypatch):
    settings.YOUTUBE_FEED_MODE = 'disabled'
    settings.YOUTUBE_API_KEY = 'key'
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'

    def fail_get(*args, **kwargs):
        raise AssertionError('HTTP should not be called in disabled mode')

    monkeypatch.setattr('apps.articles.http_client.get', fail_get, raising=False)

    from apps.articles.providers.youtube import search_youtube
    from apps.articles.services.video_task_service import VideoTaskService

    provider_result = search_youtube({'part': 'snippet', 'q': 'generic news', 'type': 'video', 'key': 'key'})
    task_result = VideoTaskService().run_latest_news_videos(RetryStub())

    assert provider_result['status'] == 'disabled'
    assert task_result['status'] == 'disabled'


@pytest.mark.django_db
def test_client_first_mode_prioritizes_client_channel(settings, monkeypatch):
    settings.YOUTUBE_FEED_MODE = 'client_first'
    settings.CLIENT_YOUTUBE_CHANNEL_ID = 'CLIENT_CHAN'
    settings.CLIENT_YOUTUBE_CHANNEL_NAME = 'Client News'
    settings.YOUTUBE_API_KEY = 'key'
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'name': 'Trusted Channel', 'channel_id': 'TRUSTED_CHAN'}],
        raising=False,
    )
    seen_channels = []

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if 'search' in url:
            seen_channels.append(params.get('channelId'))
            channel_id = params.get('channelId')
            if channel_id == 'CLIENT_CHAN':
                items = [{
                    'id': {'videoId': 'client_first_live'},
                    'snippet': {
                        'title': 'Client First Live',
                        'description': 'desc',
                        'channelTitle': 'Client News',
                        'publishedAt': '2026-06-02T00:00:00Z',
                        'thumbnails': {'high': {'url': 'https://img.example/client.jpg'}},
                        'liveBroadcastContent': 'live',
                    },
                }]
            else:
                items = []
            return type('Resp', (), {
                'status_code': 200,
                'text': '',
                'json': lambda self: {'items': items},
                'raise_for_status': lambda self: None,
            })()
        return type('Resp', (), {
            'status_code': 200,
            'text': '',
            'json': lambda self: {'items': []},
            'raise_for_status': lambda self: None,
        })()

    monkeypatch.setattr('apps.articles.http_client.get', fake_get, raising=False)

    from apps.articles.services.livenews_service import LiveNewsService

    result = LiveNewsService().run(RetryStub())

    assert result['status'] == 'success'
    assert seen_channels[:2] == ['CLIENT_CHAN', 'TRUSTED_CHAN']

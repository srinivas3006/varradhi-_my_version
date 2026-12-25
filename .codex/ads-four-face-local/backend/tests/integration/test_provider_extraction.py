import pytest
import requests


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


def test_newsapi_provider_returns_raw_items(monkeypatch):
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append((url, params, timeout))
        return FakeResp(json_data={'articles': [{'title': 'Provider headline'}]})

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.providers.newsapi import fetch_top_headlines

    result = fetch_top_headlines('key', 'technology')

    assert result['provider'] == 'newsapi'
    assert result['status'] == 'success'
    assert result['items'] == [{'title': 'Provider headline'}]
    assert calls[0][1]['category'] == 'technology'


def test_gnews_provider_marks_rate_limit(monkeypatch):
    monkeypatch.setattr('apps.articles.http_client.get', lambda *args, **kwargs: FakeResp(status_code=429))

    from apps.articles.providers.gnews import fetch_top_headlines

    result = fetch_top_headlines('key', 'sports')

    assert result['provider'] == 'gnews'
    assert result['status'] == 'rate_limited'
    assert result['rate_limited'] is True
    assert result['items'] == []


def test_youtube_provider_uses_http_client_get(monkeypatch):
    calls = []

    def fake_get(url, params=None, timeout=None, **kwargs):
        calls.append((url, params, timeout, kwargs))
        return FakeResp(json_data={'items': [{'id': {'videoId': 'phase0_provider_vid'}}]})

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.providers.youtube import search_live_video_for_channel

    result = search_live_video_for_channel('channel-1', 'key')

    assert result['provider'] == 'youtube'
    assert result['status'] == 'success'
    assert result['items'][0]['id']['videoId'] == 'phase0_provider_vid'
    assert calls[0][1]['channelId'] == 'channel-1'
    assert calls[0][3]['youtube_scope'] == 'live'


@pytest.mark.django_db
def test_rss_provider_delegates_existing_fetch_all(monkeypatch):
    def fake_fetch_all(feeds, max_feeds=None, max_items_per_feed=None, timeout=None):
        assert max_feeds == 1
        assert max_items_per_feed == 2
        return ([{'title': 'RSS item'}], {'feeds_processed': 1, 'items_seen': 1})

    monkeypatch.setattr('apps.articles.rss_service.fetch_all', fake_fetch_all)

    from apps.articles.providers.rss import fetch_regional_feeds

    result = fetch_regional_feeds([{'name': 'Feed', 'url': 'https://example.test/rss'}], max_feeds=1, max_items_per_feed=2)

    assert result['provider'] == 'rss'
    assert result['status'] == 'success'
    assert result['items'] == [{'title': 'RSS item'}]
    assert result['stats']['feeds_processed'] == 1

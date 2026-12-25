"""Centralized CI fixtures that mock external APIs and clients.

These fixtures are lightweight and meant to be used in CI to ensure no
external network calls are made during tests. They are intentionally
autouse to apply across the test suite run in CI.
"""
import pytest
from unittest.mock import Mock


class DummyResp:
    def __init__(self, json_data=None, status_code=200):
        self._json = json_data or {}
        self.status_code = status_code

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception('HTTP error')


@pytest.fixture(autouse=True)
def mock_external_apis(monkeypatch):
    """Patch common external-facing functions to prevent real network calls."""

    # Mock YouTube video snippet fetch
    def mock_fetch_youtube_video_snippet(video_id, api_key=None, parts=('snippet', 'liveStreamingDetails')):
        return {
            'id': video_id,
            'snippet': {'title': 'CI Mock Video', 'liveBroadcastContent': 'none', 'thumbnails': {}},
            'liveStreamingDetails': {},
        }

    monkeypatch.setattr('apps.articles.services.fetch_youtube_video_snippet', mock_fetch_youtube_video_snippet, raising=False)

    def mock_search_latest_video_for_channel(channel_id, api_key=None):
        return {'id': {'videoId': 'ci_vid_123'}, 'snippet': {'title': 'CI Channel Video', 'liveBroadcastContent': 'none'}}

    monkeypatch.setattr('apps.articles.services.search_latest_video_for_channel', mock_search_latest_video_for_channel, raising=False)

    # Mock HTTP client get used across the repo
    def mock_http_get(url, params=None, timeout=10, **kwargs):
        return DummyResp({'items': []}, status_code=200)

    monkeypatch.setattr('apps.articles.http_client.get', mock_http_get, raising=False)

    # Mock boto3 S3 client creation to avoid AWS calls
    try:
        import boto3

        monkeypatch.setattr(boto3, 'client', lambda *a, **k: Mock())
    except Exception:
        pass

    # Mock firebase admin messaging if present
    try:
        import firebase_admin.messaging as fam

        monkeypatch.setattr('firebase_admin.messaging.send', lambda *a, **k: None, raising=False)
    except Exception:
        pass

    yield

from __future__ import annotations

import time
from typing import Callable

import requests
from django.conf import settings

from apps.articles.providers.registry import ProviderResult
from apps.articles.youtube_mode import (
    allows_dynamic_channel_resolution,
    allows_generic_search,
    youtube_client_only,
    youtube_feed_mode,
    youtube_ingestion_disabled,
)

YOUTUBE_SEARCH_URL = 'https://www.googleapis.com/youtube/v3/search'


def _client_channel_id() -> str:
    return (getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()


def _client_only_active() -> bool:
    return youtube_client_only()


def _blocked_result(reason: str = 'client_youtube_only') -> ProviderResult:
    return {
        'provider': 'youtube',
        'status': 'disabled',
        'items': [],
        'error': reason,
        'rate_limited': False,
    }


def _cooldown_result(error: str, *, status_code: int | None = None) -> ProviderResult:
    result = {
        'provider': 'youtube',
        'status': 'cooldown',
        'items': [],
        'error': error,
        'rate_limited': True,
    }
    if status_code is not None:
        result['status_code'] = status_code
    return result


def _is_quota_exception(exc: Exception) -> bool:
    text = str(exc).replace('_', '').replace('-', '').replace(' ', '').lower()
    return any(
        marker in text
        for marker in (
            'youtubeglobalsuspend',
            'channelcooldown',
            'quota',
            'ratelimit',
            '429',
        )
    )


def search_live_video_for_channel(channel_id: str, api_key: str, *, timeout: int = 8) -> ProviderResult:
    """Fetch a single raw YouTube live-search item for a configured channel."""
    mode = youtube_feed_mode()
    if mode == 'disabled':
        return _blocked_result('youtube_feed_disabled')
    if mode == 'client_only' and str(channel_id).strip() != _client_channel_id():
        return _blocked_result()
    try:
        from apps.articles import http_client

        params = {
            'part': 'snippet',
            'channelId': channel_id,
            'eventType': 'live',
            'type': 'video',
            'maxResults': 1,
            'key': api_key,
        }
        resp = http_client.get(YOUTUBE_SEARCH_URL, params=params, timeout=timeout, youtube_scope='live')
        status = getattr(resp, 'status_code', None)
        body = getattr(resp, 'text', '')
        if status in (403, 429) or (isinstance(body, str) and ('quota' in body.lower() or 'quotaexceeded' in body.lower())):
            return _cooldown_result('cooldown', status_code=status)
        try:
            resp.raise_for_status()
        except Exception as exc:
            return {
                'provider': 'youtube',
                'status': 'failed',
                'items': [],
                'error': str(exc),
                'rate_limited': False,
                'status_code': status,
            }
        data = resp.json() if resp is not None else {}
        items = data.get('items') if isinstance(data, dict) else None
        return {
            'provider': 'youtube',
            'status': 'success',
            'items': items if isinstance(items, list) else [],
            'error': None,
            'rate_limited': False,
            'status_code': status,
        }
    except Exception as exc:
        if _is_quota_exception(exc):
            return _cooldown_result(str(exc))
        return {
            'provider': 'youtube',
            'status': 'failed',
            'items': [],
            'error': str(exc),
            'rate_limited': False,
        }


def resolve_channel_id(query: str, api_key: str, *, timeout: int = 8) -> ProviderResult:
    """Resolve a YouTube channel identifier by handle/name search."""
    if not allows_dynamic_channel_resolution():
        return _blocked_result('dynamic_channel_resolution_disabled')
    try:
        from apps.articles import http_client

        params = {'part': 'snippet', 'q': query, 'type': 'channel', 'maxResults': 1, 'key': api_key}
        resp = http_client.get(YOUTUBE_SEARCH_URL, params=params, timeout=timeout)
        status = getattr(resp, 'status_code', None)
        resp.raise_for_status()
        data = resp.json()
        items = data.get('items') if isinstance(data, dict) else None
        return {
            'provider': 'youtube',
            'status': 'success',
            'items': items if isinstance(items, list) else [],
            'error': None,
            'rate_limited': status in (403, 429),
            'status_code': status,
        }
    except Exception as exc:
        return {
            'provider': 'youtube',
            'status': 'failed',
            'items': [],
            'error': str(exc),
            'rate_limited': False,
        }


def search_youtube(
    params: dict,
    *,
    max_attempts: int = 3,
    backoff_base: float = 1.5,
    timeout: int = 10,
    youtube_scope: str = 'generic_search',
    sleep: Callable[[int], None] = time.sleep,
    structured_log: Callable[..., None] | None = None,
) -> ProviderResult:
    """Run a raw YouTube search request with the existing retry semantics."""
    mode = youtube_feed_mode()
    if mode == 'disabled':
        return _blocked_result('youtube_feed_disabled')
    if mode == 'client_only' and str((params or {}).get('channelId') or '').strip() != _client_channel_id():
        return _blocked_result('generic_youtube_search_disabled')
    if mode == 'client_first':
        return _blocked_result('generic_youtube_search_disabled')
    attempt = 0
    while attempt < max_attempts:
        attempt += 1
        try:
            from apps.articles import http_client

            resp = http_client.get(YOUTUBE_SEARCH_URL, params=params, timeout=timeout, youtube_scope=youtube_scope)
        except Exception as exc:
            if _is_quota_exception(exc):
                if structured_log:
                    structured_log('warning', 'youtube_rate_limit_skip', provider='search', error=str(exc))
                return _cooldown_result(str(exc))
            if attempt < max_attempts:
                sleep(int((backoff_base ** attempt)))
                if structured_log:
                    structured_log('warning', 'youtube_network_retry', provider='search', attempt=attempt, error=str(exc))
                continue
            if structured_log:
                structured_log('error', 'youtube_network_failed', provider='search', error=str(exc))
            return {
                'provider': 'youtube',
                'status': 'failed',
                'items': [],
                'error': str(exc),
                'rate_limited': False,
            }

        status = getattr(resp, 'status_code', None)
        if status == 403:
            if structured_log:
                structured_log('warning', 'quota_or_forbidden', provider='search', status=403, body=getattr(resp, 'text', ''))
            return {
                'provider': 'youtube',
                'status': 'forbidden',
                'items': [],
                'error': getattr(resp, 'text', ''),
                'rate_limited': True,
                'status_code': status,
            }
        if status == 429:
            if structured_log:
                structured_log('warning', 'rate_limited', provider='search', status=429)
            return {
                'provider': 'youtube',
                'status': 'rate_limited',
                'items': [],
                'error': None,
                'rate_limited': True,
                'status_code': status,
            }
        if status and 500 <= status < 600:
            if attempt < max_attempts:
                sleep(int((backoff_base ** attempt)))
                if structured_log:
                    structured_log('warning', 'youtube_5xx_retry', provider='search', status=status, attempt=attempt)
                continue
            if structured_log:
                structured_log('error', 'youtube_5xx_failed', provider='search', status=status)
            return {
                'provider': 'youtube',
                'status': 'server_error',
                'items': [],
                'error': None,
                'rate_limited': False,
                'status_code': status,
            }

        try:
            resp.raise_for_status()
        except requests.RequestException as exc:
            if attempt < max_attempts:
                sleep(int((backoff_base ** attempt)))
                continue
            return {
                'provider': 'youtube',
                'status': 'failed',
                'items': [],
                'error': str(exc),
                'rate_limited': False,
                'status_code': status,
            }

        try:
            data = resp.json()
        except ValueError:
            if structured_log:
                structured_log('error', 'invalid_json', provider='search')
            return {
                'provider': 'youtube',
                'status': 'invalid_json',
                'items': [],
                'error': 'invalid_json',
                'rate_limited': False,
                'status_code': status,
            }

        items = data.get('items') if isinstance(data, dict) else None
        if not isinstance(items, list):
            return {
                'provider': 'youtube',
                'status': 'invalid_items',
                'items': [],
                'error': 'invalid_items',
                'rate_limited': False,
                'status_code': status,
            }
        return {
            'provider': 'youtube',
            'status': 'success',
            'items': items,
            'error': None,
            'rate_limited': False,
            'status_code': status,
        }

    return {
        'provider': 'youtube',
        'status': 'failed',
        'items': [],
        'error': 'max_attempts_exhausted',
        'rate_limited': False,
    }

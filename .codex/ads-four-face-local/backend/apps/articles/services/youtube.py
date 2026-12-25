"""YouTube-related service helpers extracted from legacy services module.
"""
from requests import RequestException
from django.conf import settings

from apps.articles.youtube_mode import (
    allows_dynamic_channel_resolution,
    allows_generic_search,
    youtube_client_only,
    youtube_ingestion_disabled,
)


def _client_channel_id() -> str:
    return (getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()


def _client_only_active() -> bool:
    return youtube_client_only()


def fetch_youtube_video_snippet(video_id: str, api_key: str, parts: tuple = ('snippet', 'liveStreamingDetails')) -> dict | None:
    if not video_id or not api_key:
        return None
    url = 'https://www.googleapis.com/youtube/v3/videos'
    params = {'part': ','.join(parts), 'id': video_id, 'key': api_key}
    from ..http_client import get as http_get
    resp = http_get(url, params=params, timeout=8, youtube_scope='video_details')
    resp.raise_for_status()
    data = resp.json()
    items = data.get('items') or []
    return items[0] if items else None


def search_latest_video_for_channel(channel_id: str, api_key: str) -> dict | None:
    if not channel_id or not api_key:
        return None
    if youtube_ingestion_disabled():
        return None
    if youtube_client_only() and str(channel_id).strip() != _client_channel_id():
        return None
    url = 'https://www.googleapis.com/youtube/v3/search'
    params = {
        'part': 'snippet',
        'channelId': channel_id,
        'order': 'date',
        'type': 'video',
        'maxResults': 1,
        'key': api_key,
    }
    from ..http_client import get as http_get
    resp = http_get(url, params=params, timeout=8, youtube_scope='latest_video_helper')
    resp.raise_for_status()
    data = resp.json()
    items = data.get('items') or []
    return items[0] if items else None


def resolve_youtube_live_status(search_item: dict | None = None, video_item: dict | None = None, title: str = "", concurrent_viewers: int | None = None) -> dict:
    live = False
    live_status = 'none'
    viewers = None
    try:
        if isinstance(video_item, dict):
            vsnip = (video_item.get('snippet') or {}) if isinstance(video_item.get('snippet', {}), dict) else {}
            v_live = vsnip.get('liveBroadcastContent')
            if isinstance(v_live, str) and v_live.lower() == 'live':
                live = True
                live_status = 'live_snippet'
            lsd = video_item.get('liveStreamingDetails')
            if lsd:
                live = True
                if live_status == 'none':
                    live_status = 'live_streamingDetails'
                try:
                    cv = lsd.get('concurrentViewers')
                    if cv is not None:
                        viewers = int(cv)
                except Exception:
                    try:
                        viewers = int(concurrent_viewers) if concurrent_viewers is not None else None
                    except Exception:
                        viewers = None
        if not live and isinstance(search_item, dict):
            ssnip = (search_item.get('snippet') or {}) if isinstance(search_item.get('snippet', {}), dict) else {}
            s_live = ssnip.get('liveBroadcastContent')
            if isinstance(s_live, str) and s_live.lower() == 'live':
                live = True
                live_status = 'live_search_snippet'
        if not live and concurrent_viewers:
            try:
                if int(concurrent_viewers) > 0:
                    live = True
                    live_status = 'live_concurrent_viewers'
                    viewers = int(concurrent_viewers)
            except Exception:
                pass
        if not live and isinstance(title, str):
            t = title.lower() or ''
            heuristics = ['live', 'watch live', 'livestream', 'live:', '🔴live', '🔴 live']
            for kw in heuristics:
                if kw in t:
                    live = True
                    live_status = 'heuristic_title'
                    break
    except Exception:
        live = False
        live_status = 'error'
    return {'is_live': bool(live), 'live_status': live_status, 'viewer_count': int(viewers) if viewers is not None else None}

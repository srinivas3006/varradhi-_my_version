from django.core.cache import cache

from apps.articles.feed_cache import delete_cache_pattern
from apps.core.utils.logging import structured_log

VIDEO_FEED_TTL = 60


def _make_key(prefix: str, **kwargs) -> str:
    parts = [prefix]
    for k in sorted(kwargs.keys()):
        parts.append(f'{k}={kwargs[k]}')
    return '|'.join(parts)


def get_cached_video_feed(lang: str = '', cursor: str | None = None, page_size: int = 20):
    key = _make_key('video_feed', lang=lang or '', cursor=cursor or '', ps=page_size)
    try:
        val = cache.get(key)
        if val is not None:
            structured_log('info', 'feed_cache_hit', cache_key=key)
        else:
            structured_log('info', 'feed_cache_miss', cache_key=key)
        return val
    except Exception:
        structured_log('warning', 'feed_cache_get_failed', cache_key=key)
        return None


def set_cached_video_feed(data, lang: str = '', cursor: str | None = None, page_size: int = 20):
    key = _make_key('video_feed', lang=lang or '', cursor=cursor or '', ps=page_size)
    try:
        cache.set(key, data, VIDEO_FEED_TTL)
        structured_log('info', 'feed_cache_set', cache_key=key)
    except Exception:
        structured_log('warning', 'feed_cache_set_failed', cache_key=key)


def invalidate_video_feed():
    try:
        delete_cache_pattern('video_feed|*')
        structured_log('info', 'feed_cache_invalidated', pattern='video_feed|*')
    except Exception:
        structured_log('warning', 'feed_cache_invalidate_failed', pattern='video_feed|*')


def invalidate_shorts_feed():
    try:
        # Shorts currently share the video_feed cache prefix but are invalidated
        # separately by callers so future shorts-specific keys are covered too.
        delete_cache_pattern('video_feed|*')
        delete_cache_pattern('shorts_feed|*')
        structured_log('info', 'shorts_cache_invalidated', patterns=['video_feed|*', 'shorts_feed|*'])
    except Exception:
        structured_log('warning', 'shorts_cache_invalidate_failed', patterns=['video_feed|*', 'shorts_feed|*'])

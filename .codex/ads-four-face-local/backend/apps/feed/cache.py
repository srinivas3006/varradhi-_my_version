from __future__ import annotations

import hashlib
import json

from django.conf import settings
from django.core.cache import cache

from apps.articles.feed_cache import delete_cache_pattern
from apps.core.utils.logging import structured_log


NAMESPACE = 'unified_feed'


def make_cache_key(**parts) -> str:
    payload = json.dumps(parts, sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]
    return f'{NAMESPACE}:v1:{digest}'


def get_cached_feed(key: str):
    value = cache.get(key)
    structured_log('info', 'unified_feed_cache_hit' if value is not None else 'unified_feed_cache_miss', cache_key=key)
    return value


def set_cached_feed(key: str, value, ttl: int | None = None) -> None:
    ttl = int(ttl or getattr(settings, 'UNIFIED_FEED_CACHE_TTL_SECONDS', 60))
    cache.set(key, value, ttl)
    structured_log('info', 'unified_feed_cache_set', cache_key=key, ttl=ttl)


def invalidate_unified_feed() -> None:
    pattern = f'{NAMESPACE}:*'
    delete_cache_pattern(pattern)
    structured_log('info', 'unified_feed_cache_invalidated', pattern=pattern)

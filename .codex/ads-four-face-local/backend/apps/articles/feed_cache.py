"""
Redis-backed regional feed cache service.
Provides get/set/invalidate helpers and Prometheus metrics.
"""
from __future__ import annotations

import logging
import re
import time
from fnmatch import fnmatch
from typing import Any, Optional, Tuple

from django.core.cache import cache
from django.conf import settings

from apps.core.utils.logging import structured_log
from apps.core import metrics

logger = logging.getLogger(__name__)

# Default TTL (seconds). Resolved at call time from settings to avoid import-time settings access.
DEFAULT_TTL = 90

# Batch invalidation state: when _batch_mode is True, calls to `invalidate_for_article`
# will be recorded and flushed later via `flush_batched_invalidations` to perform
# a single set of cache deletes instead of many per-article deletes.
_batch_mode = False
_pending_regions: set[tuple[str, str]] = set()


def _cache_safe(value: Optional[str], default: str) -> str:
    text = (value or '').strip().lower() or default
    return re.sub(r'[^a-z0-9_.-]+', '-', text).strip('-') or default


def _normalize_region(state: Optional[str], district: Optional[str]) -> Tuple[str, str]:
    return _cache_safe(state, 'national'), _cache_safe(district, 'all')


def make_cache_key(
    state: Optional[str] = None,
    district: Optional[str] = None,
    city: Optional[str] = None,
    village: Optional[str] = None,
    subdistrict: Optional[str] = None,
    page: Optional[int] = None,
    page_size: Optional[int] = None,
    lang: Optional[str] = None,
    category: Optional[str] = None,
    cursor: Optional[str] = None,
) -> str:
    # Backward compatibility for older positional callers:
    # make_cache_key(state, district, page, page_size, lang)
    if isinstance(city, int):
        page, page_size, lang = city, village, subdistrict
        city = village = subdistrict = None
    s, d = _normalize_region(state, district)
    city = _cache_safe(city, 'all')
    village = _cache_safe(village, 'all')
    subdistrict = _cache_safe(subdistrict, 'all')
    lang = _cache_safe(lang, 'all')
    category = _cache_safe(category, 'all')
    if cursor:
        page_token = 'cursor:%s' % (cursor,)
    else:
        page_token = 'page:%s:size:%s' % (page or 1, page_size or 20)
    return 'feed:%s:%s:city:%s:village:%s:subdistrict:%s:lang:%s:cat:%s:%s' % (
        s,
        d,
        city,
        village,
        subdistrict,
        lang,
        category,
        page_token,
    )


def get_cached_feed(state: Optional[str] = None, district: Optional[str] = None, city: Optional[str] = None, village: Optional[str] = None, subdistrict: Optional[str] = None, page: Optional[int] = None, page_size: Optional[int] = None, lang: Optional[str] = None, category: Optional[str] = None, cursor: Optional[str] = None) -> Any:
    key = make_cache_key(state, district, city, village, subdistrict, page, page_size, lang, category, cursor)
    try:
        val = cache.get(key)
        region_label = f"{(state or 'national').lower()}:{(district or 'all').lower()}"
        if val is None:
            metrics.FEED_CACHE_MISSES.labels(region=region_label).inc()
            structured_log('info', 'cache_miss', cache_key=key, region=region_label)
            return None
        metrics.FEED_CACHE_HITS.labels(region=region_label).inc()
        structured_log('info', 'cache_hit', cache_key=key, region=region_label)
        return val
    except Exception as exc:
        logger.exception('Feed cache get failed: %s', exc)
        return None


def set_cached_feed(value: Any, state: Optional[str] = None, district: Optional[str] = None, city: Optional[str] = None, village: Optional[str] = None, subdistrict: Optional[str] = None, page: Optional[int] = None, page_size: Optional[int] = None, lang: Optional[str] = None, category: Optional[str] = None, cursor: Optional[str] = None, ttl: Optional[int] = None) -> None:
    key = make_cache_key(state, district, city, village, subdistrict, page, page_size, lang, category, cursor)
    ttl = int(ttl or getattr(settings, 'FEED_CACHE_TTL_SECONDS', DEFAULT_TTL) or DEFAULT_TTL)
    try:
        cache.set(key, value, ttl)
        region_label = f"{(state or 'national').lower()}:{(district or 'all').lower()}"
        structured_log('info', 'cache_set', cache_key=key, region=region_label, ttl=ttl)
    except Exception:
        logger.exception('Feed cache set failed for key %s', key)


def invalidate_region(state: Optional[str] = None, district: Optional[str] = None) -> None:
    """Invalidate feed cache for a specific region (state/district). If state is None, invalidate all regions.

    Uses cache.delete_pattern when available for efficiency on redis backend.
    """
    s, d = _normalize_region(state, district)
    pattern = f'feed:{s}:{d}:*'
    try:
        delete_cache_pattern(pattern)
        metrics.FEED_CACHE_INVALIDATIONS.labels(region=f'{s}:{d}').inc()
        structured_log('info', 'cache_invalidate', pattern=pattern, region=f'{s}:{d}')
    except Exception as exc:
        logger.exception('Failed to invalidate feed cache pattern %s: %s', pattern, exc)


def invalidate_all() -> None:
    try:
        delete_cache_pattern('feed:*')
        metrics.FEED_CACHE_INVALIDATIONS.labels(region='all').inc()
        structured_log('info', 'cache_invalidate_all', pattern='feed:*')
    except Exception as exc:
        logger.exception('Failed to invalidate all feed cache: %s', exc)


def delete_cache_pattern(pattern: str) -> None:
    """Best-effort pattern delete across redis and local test cache backends."""
    try:
        if hasattr(cache, 'delete_pattern'):
            cache.delete_pattern(pattern)
            return
        client = getattr(cache, 'client', None)
        if client:
            try:
                client.delete_pattern(pattern)
                return
            except Exception:
                pass

        raw_cache = getattr(cache, '_cache', None)
        if raw_cache is not None:
            expire_info = getattr(cache, '_expire_info', None)
            for raw_key in list(raw_cache.keys()):
                key_text = str(raw_key)
                logical_key = key_text.split(':', 2)[-1] if key_text.startswith(':') else key_text
                if fnmatch(key_text, pattern) or fnmatch(logical_key, pattern):
                    try:
                        cache.delete(logical_key)
                    except Exception:
                        try:
                            raw_cache.pop(raw_key, None)
                            if expire_info is not None:
                                expire_info.pop(raw_key, None)
                        except Exception:
                            pass
    except Exception as exc:
        logger.exception('Failed deleting cache pattern %s: %s', pattern, exc)


def invalidate_article_keys(article_or_id) -> None:
    try:
        article_id = getattr(article_or_id, 'id', article_or_id)
        if article_id:
            delete_cache_pattern(f'article:{article_id}:*')
            structured_log('info', 'article_cache_invalidate', pattern=f'article:{article_id}:*')
    except Exception as exc:
        logger.exception('Failed to invalidate article cache keys for %s: %s', article_or_id, exc)


def begin_batch_invalidation() -> None:
    """Begin collecting invalidation targets instead of performing immediate deletes."""
    global _batch_mode, _pending_regions
    _batch_mode = True
    _pending_regions = set()
    try:
        structured_log('info', 'RSS_CACHE_INVALIDATION_BATCH_MODE_START')
    except Exception:
        pass


def flush_batched_invalidations() -> None:
    """Flush any collected invalidation targets and perform minimal cache deletions.

    If national scope is present in the collected regions we simply invalidate all feeds once.
    """
    global _batch_mode, _pending_regions
    try:
        regions = set(_pending_regions or [])
        _pending_regions = set()
        _batch_mode = False
        if not regions:
            try:
                structured_log('info', 'RSS_CACHE_INVALIDATION_BATCH_EMPTY')
            except Exception:
                pass
            return

        # If national present, invalidate all once and skip per-region deletes
        if any(r == ('national', 'all') for r in regions):
            try:
                invalidate_all()
                structured_log('info', 'RSS_CACHE_INVALIDATION_BATCH', regions=['national:all'], method='invalidate_all')
            except Exception:
                pass
            return

        # Otherwise, call invalidate_region for each unique region
        performed = []
        for (s, d) in regions:
            try:
                invalidate_region(s, d)
                performed.append(f"{s}:{d}")
            except Exception:
                pass
        try:
            structured_log('info', 'RSS_CACHE_INVALIDATION_BATCH', regions=performed, method='invalidate_region')
        except Exception:
            logger.info('RSS_CACHE_INVALIDATION_BATCH %s', performed)
    except Exception as exc:
        logger.exception('Failed flushing batched invalidations: %s', exc)


def invalidate_for_article(article) -> None:
    """Invalidate caches impacted by a specific article.

    Strategy:
      - Invalidate caches for article.state/article.district
      - Also invalidate national/all caches to be safe
    """
    try:
        state = getattr(article, 'state', None)
        district = getattr(article, 'district', None)
        # When in batch mode, record the region and skip immediate deletes
        if _batch_mode:
            try:
                s, d = _normalize_region(state, district)
                _pending_regions.add((s, d))
                try:
                    structured_log('debug', 'RSS_CACHE_INVALIDATION_SKIPPED', article_id=str(getattr(article, 'id', None)), region=f'{s}:{d}')
                except Exception:
                    pass
            except Exception:
                pass
            return

        # Immediate invalidation (normal path)
        invalidate_region(state, district)
        # Also invalidate national/all
        invalidate_region(None, None)
    except Exception as exc:
        logger.exception('Failed to invalidate cache for article %s: %s', getattr(article, 'id', None), exc)

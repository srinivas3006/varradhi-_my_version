"""Redis-backed lightweight YouTube quota & channel cooldown manager.

Implements per-channel cooldowns and a global suspend key when 429s occur.
Uses Django cache (assumed Redis) for distributed coordination.
"""
from __future__ import annotations

from django.core.cache import cache
from django.conf import settings
import time
import logging
from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)

# Keys and defaults
GLOBAL_SUSPEND_KEY = 'youtube:quota:suspend'
CHANNEL_LAST_POLL_KEY = 'youtube:last_poll:{scope}:{channel_id}'
DEFAULT_CHANNEL_COOLDOWN = 600  # seconds
DEFAULT_GLOBAL_SUSPEND = 1800  # seconds when unknown
DEFAULT_RETRY_AFTER_MAX = 3600  # seconds


def _int_setting(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default) or default)
    except (TypeError, ValueError):
        return default
    return max(1, value)


def _bounded_ttl(seconds: int | None, default: int) -> int:
    fallback = _int_setting('YOUTUBE_GLOBAL_SUSPEND_SECONDS', default)
    cap = _int_setting('YOUTUBE_RETRY_AFTER_MAX_SECONDS', DEFAULT_RETRY_AFTER_MAX)
    try:
        ttl = int(seconds) if seconds is not None else fallback
    except (TypeError, ValueError):
        ttl = fallback
    return max(1, min(ttl, cap))


def is_globally_suspended() -> bool:
    try:
        return bool(cache.get(GLOBAL_SUSPEND_KEY))
    except Exception:
        structured_log('warning', 'youtube_quota_suspend_check_failed')
        return False


def set_global_suspend(seconds: int | None = None, *, reason: str = 'rate_limited') -> None:
    ttl = _bounded_ttl(seconds, DEFAULT_GLOBAL_SUSPEND)
    try:
        cache.set(GLOBAL_SUSPEND_KEY, int(time.time()), ttl)
        logger.info('youtube_quota: global suspend set for %s seconds', ttl)
        structured_log('warning', 'youtube_quota_global_suspend_set', ttl=ttl, reason=reason)
    except Exception:
        logger.exception('youtube_quota: failed to set global suspend')


def try_acquire_channel_lock(channel_id: str | None, cooldown: int | None = None, scope: str = 'default') -> bool:
    """Attempt to acquire a per-channel cooldown lock. Returns True if allowed (lock acquired), False otherwise.

    Implemented with cache.add which is atomic in Django Redis cache.
    """
    if not channel_id:
        return True
    safe_scope = str(scope or 'default').strip() or 'default'
    key = CHANNEL_LAST_POLL_KEY.format(scope=safe_scope, channel_id=channel_id)
    ttl = int(cooldown or _int_setting('YOUTUBE_CHANNEL_COOLDOWN_SECONDS', DEFAULT_CHANNEL_COOLDOWN))
    try:
        # cache.add returns True if key was set (i.e., no existing recent poll)
        acquired = cache.add(key, int(time.time()), ttl)
        if not acquired:
            logger.debug('youtube_quota: channel %s cooldown active', channel_id)
            structured_log('info', 'youtube_channel_cooldown_active', channel_id=channel_id, scope=safe_scope, ttl=ttl)
        else:
            structured_log('debug', 'youtube_channel_cooldown_acquired', channel_id=channel_id, scope=safe_scope, ttl=ttl)
        return bool(acquired)
    except Exception:
        # On cache failure be permissive (allow poll) but log
        logger.exception('youtube_quota: channel lock check failed for %s', channel_id)
        return True


def handle_rate_limit(retry_after: int | None = None, *, reason: str = 'rate_limited') -> None:
    """Set global YouTube cooldown after quota or rate-limit responses."""
    try:
        set_global_suspend(retry_after, reason=reason)
    except Exception:
        logger.exception('youtube_quota: failed handling rate limit')


def handle_429(retry_after: int | None = None) -> None:
    """Backward-compatible 429 handler."""
    handle_rate_limit(retry_after, reason='http_429')

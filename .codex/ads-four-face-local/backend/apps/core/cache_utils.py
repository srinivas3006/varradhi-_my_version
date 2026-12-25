import hashlib
import json
from contextlib import contextmanager
from django.core.cache import cache
from django_redis import get_redis_connection
import time
from apps.core.metrics import CACHE_HIT, CACHE_MISS


def make_cache_key(prefix: str, *parts, version: int = 1) -> str:
    """Create a deterministic cache key with optional versioning."""
    raw = ':'.join([str(p) for p in parts])
    h = hashlib.sha1(raw.encode('utf-8'), usedforsecurity=False).hexdigest()[:16]
    return f"{prefix}:v{version}:{h}"


@contextmanager
def redis_lock(key: str, timeout: int = 10):
    """Simple redis lock context using django-redis client."""
    conn = get_redis_connection('default')
    lock = conn.lock(f"lock:{key}", timeout=timeout)
    acquired = lock.acquire(blocking=True)
    try:
        yield acquired
    finally:
        try:
            lock.release()
        except Exception:
            pass


def get_or_set_with_lock(key: str, factory, timeout: int = 300, lock_timeout: int = 10, version: int = 1):
    """Get cached value or set it under redis lock to prevent stampede.

    `factory` is a callable returning the value to cache.
    """
    full_key = f"{key}:v{version}"
    val = cache.get(full_key)
    if val is not None:
        try:
            CACHE_HIT.labels(cache_name='default').inc()
        except Exception:
            pass
        return val

    with redis_lock(full_key, timeout=lock_timeout) as acquired:
        # Check again after acquiring lock
        val = cache.get(full_key)
        if val is not None:
            try:
                CACHE_HIT.labels(cache_name='default').inc()
            except Exception:
                pass
            return val
        val = factory()
        try:
            CACHE_MISS.labels(cache_name='default').inc()
        except Exception:
            pass
        cache.set(full_key, val, timeout=timeout)
        return val

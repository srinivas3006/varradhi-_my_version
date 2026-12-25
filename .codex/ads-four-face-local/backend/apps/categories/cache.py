"""Cache invalidation helpers for public category responses."""

from apps.articles.feed_cache import delete_cache_pattern


def invalidate_category_cache() -> None:
    """Best-effort invalidation for Django cache_page category keys.

    Django cache_page keys include the request path in backend-specific forms,
    so keep a few narrow path/category patterns instead of clearing the whole
    cache namespace.
    """
    for pattern in (
        '*api/v1/categories*',
        '*.categories.*',
        '*categories*',
    ):
        delete_cache_pattern(pattern)

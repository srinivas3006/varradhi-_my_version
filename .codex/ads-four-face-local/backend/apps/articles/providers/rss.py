from __future__ import annotations

from apps.articles import rss_service
from apps.articles.providers.registry import ProviderResult


def fetch_regional_feeds(
    feeds: list,
    *,
    max_feeds: int | None = None,
    max_items_per_feed: int | None = None,
    timeout: tuple = (5, 20),
) -> ProviderResult:
    """Fetch configured RSS feeds through the existing RSS service."""
    items, stats = rss_service.fetch_all(
        feeds,
        max_feeds=max_feeds,
        max_items_per_feed=max_items_per_feed,
        timeout=timeout,
    )
    return {
        'provider': 'rss',
        'status': 'success',
        'items': items,
        'error': None,
        'rate_limited': False,
        'stats': stats,
    }

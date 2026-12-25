from __future__ import annotations

from apps.core.utils.logging import structured_log


class RefreshService:
    def run_trending(self, task_self):
        """Lightweight task to refresh/warm trending keywords and related caches.

        Calls SearchService.get_trending_keywords to ensure any caches or
        analytics warmed for downstream UI.
        """
        try:
            from apps.search.services import SearchService
            from django.core.cache import cache

            trending = SearchService.get_trending_keywords(days=1, limit=50)
            cache.set('search:trending:1d', trending, 60 * 10)
            structured_log('info', 'refresh_trending_complete', count=len(trending))
            return {'status': 'ok', 'count': len(trending)}
        except Exception as exc:
            structured_log('error', 'refresh_trending_failed', error=str(exc))
            return {'status': 'failed', 'error': str(exc)}

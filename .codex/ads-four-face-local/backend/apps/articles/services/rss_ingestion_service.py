from __future__ import annotations

import logging
import os
import re
import time
import requests

from celery.exceptions import MaxRetriesExceededError
from django.conf import settings
from django.db import DatabaseError, IntegrityError
from django.utils import timezone
from django.utils.html import strip_tags
from requests.exceptions import RequestException

from apps.core.utils.logging import structured_log
from apps.articles.normalization import normalize_newsapi_item as _normalize_newsapi_item
from apps.articles.normalization import normalize_gnews_item as _normalize_gnews_item
from apps.articles.persistence.article_persistence import persist_articles as _persist_normalized_items

logger = logging.getLogger(__name__)

class RSSIngestionService:
    def run(self, task_self):
        """Fetch configured regional RSS feeds (AP / Telangana) and persist them.

        This task is idempotent and safe to run frequently. It delegates parsing to
        `apps.articles.rss_service` and reuses the local `_persist_normalized_items`
        helper for normalization/dedupe/classification.
        """
        if not bool(getattr(settings, 'ENABLE_LEGACY_INGESTION', False)):
            return {'status': 'disabled', 'reason': 'legacy_ingestion_disabled'}
        if not bool(getattr(settings, 'ENABLE_EXTERNAL_RSS', False)):
            return {'status': 'disabled', 'reason': 'external_rss_disabled'}

        from apps.articles.rss_sources import REGIONAL_RSS_FEEDS
        from apps.articles.providers.rss import fetch_regional_feeds
        from apps.articles.services import ArticleService
        from apps.core.metrics import REGIONAL_ARTICLES_INGESTED, RSS_FETCH_FAILURES

        try:
            structured_log('info', 'rss_fetch_started', sources=len(REGIONAL_RSS_FEEDS))
        except Exception:
            pass

        # Use the rss_service.fetch_all which validates sources and tries candidate urls per-source.
        try:
            # Reduce noisy SQL debug logs during bulk ingest
            try:
                import logging as _logging
                _logging.getLogger('django.db.backends').setLevel(_logging.WARNING)
            except Exception:
                pass

            # Safety caps and time limit for regional fetch
            MAX_FEEDS = 50
            MAX_ITEMS_PER_FEED = 100
            MAX_DURATION_SECONDS = 300
            import time as _time
            start_ts = _time.time()

            # Ensure DB connection healthy before doing network-heavy work. Avoid
            # closing the active transaction connection during pytest/PostgreSQL
            # characterization tests.
            try:
                from django.db import connection
                try:
                    if getattr(connection, 'connection', None) is None:
                        connection.ensure_connection()
                    try:
                        structured_log('info', 'RSS_DB_CONNECTION_INIT')
                    except Exception:
                        logger.info('RSS_DB_CONNECTION_INIT')
                except Exception:
                    pass
            except Exception:
                pass

            t_fetch0 = _time.monotonic()
            provider_result = fetch_regional_feeds(
                REGIONAL_RSS_FEEDS,
                max_feeds=MAX_FEEDS,
                max_items_per_feed=MAX_ITEMS_PER_FEED,
                timeout=(5, 20),
            )
            aggregated = provider_result.get('items') or []
            rss_stats = provider_result.get('stats') or {}
            t_fetch1 = _time.monotonic()
            try:
                structured_log('info', 'RSS_STAGE_DURATION', stage='feed_download', duration=(t_fetch1 - t_fetch0))
            except Exception:
                logger.info('RSS_STAGE_DURATION feed_download %s', (t_fetch1 - t_fetch0))
        except Exception as exc:
            try:
                structured_log('error', 'rss_fetch_all_failed', error=str(exc))
            except Exception:
                pass
            try:
                RSS_FETCH_FAILURES.labels(source='all').inc()
            except Exception:
                pass
            aggregated = []

        from apps.articles.models import Article

        items_list = aggregated or []
        if not items_list:
            structured_log('info', 'rss_no_items')
            return {'status': 'no_items', 'fetched': 0, 'skipped': 0, 'failed': 0}

        # Persist using existing helper which performs classification, scoring and dedupe
        try:
            # default_category None: leave category assignment to classifier/default path
            # diagnostics: count regional before
            try:
                regional_before = Article.objects.filter(is_regional=True).count()
            except Exception:
                regional_before = None

            # Emergency time-limited breaker while persisting
            try:
                import time as _time
                if _time.time() - start_ts > MAX_DURATION_SECONDS:
                    structured_log('warning', 'rss_time_limit_reached', duration_seconds=_time.time() - start_ts)
                    return {'status': 'timeout', 'fetched': 0, 'skipped': 0, 'failed': 0}
            except Exception:
                pass

            fetched, skipped, failed, created, updated = _persist_normalized_items(items_list, default_category=None, categories_cache=None, mark_regional=True, db_connection_initialized=True)
            try:
                regional_after = Article.objects.filter(is_regional=True).count()
            except Exception:
                regional_after = None
            try:
                ArticleService.invalidate_feed_cache()
            except Exception:
                pass
            # Summary
            try:
                duration = _time.time() - start_ts
            except Exception:
                duration = None
            try:
                structured_log('info', 'rss_ingest_complete', fetched=fetched, skipped=skipped, failed=failed, created=created, updated=updated, regional_before=regional_before, regional_after=regional_after, feeds_processed=rss_stats.get('feeds_processed') if isinstance(rss_stats, dict) else None, items_seen=rss_stats.get('items_seen') if isinstance(rss_stats, dict) else None, duration=duration)
            except Exception:
                logger.info('rss_ingest_complete fetched=%s skipped=%s failed=%s', fetched, skipped, failed)
            return {'status': 'success', 'fetched': fetched, 'skipped': skipped, 'failed': failed, 'created': created, 'updated': updated, 'feeds_processed': rss_stats.get('feeds_processed') if isinstance(rss_stats, dict) else None, 'items_seen': rss_stats.get('items_seen') if isinstance(rss_stats, dict) else None, 'duration': duration}
        except Exception as exc:
            structured_log('error', 'rss_ingest_failed', error=str(exc))
            try:
                raise task_self.retry(exc=exc)
            except MaxRetriesExceededError:
                return {'status': 'failed', 'error': str(exc)}

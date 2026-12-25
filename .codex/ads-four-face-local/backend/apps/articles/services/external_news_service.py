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

class ExternalNewsService:
    def run(self, task_self):
        """
        Fetch articles from NewsAPI and GNews every 15 minutes.
        Deduplicates by URL hash â€” safe to run repeatedly.
        """
        if not bool(getattr(settings, 'ENABLE_LEGACY_INGESTION', False)):
            return {'status': 'disabled', 'reason': 'legacy_ingestion_disabled'}
        if not bool(getattr(settings, 'ENABLE_EXTERNAL_NEWS', False)):
            return {'status': 'disabled', 'reason': 'external_news_disabled'}

        from apps.categories.models import Category
        from apps.articles.services import ArticleService

        # Resolve API keys from Django settings (preferred) or environment as fallback.
        # Use django.conf.settings to ensure values are resolved at runtime in worker processes.
        news_api_key = getattr(settings, 'NEWS_API_KEY', None) or os.environ.get('NEWS_API_KEY')
        gnews_api_key = getattr(settings, 'GNEWS_API_KEY', None) or os.environ.get('GNEWS_API_KEY')

        from apps.core.metrics import FETCH_EXTERNAL_NEWS, EXTERNAL_API_SUCCESS, EXTERNAL_API_FAILURE

        providers_used: list[str] = []
        try:
            FETCH_EXTERNAL_NEWS.inc()
        except Exception:
            pass
        newsapi_enabled = bool(getattr(settings, 'ENABLE_NEWSAPI', False))
        gnews_enabled = bool(getattr(settings, 'ENABLE_GNEWS', False))

        if news_api_key and newsapi_enabled:
            providers_used.append('NewsAPI')
        if gnews_api_key and gnews_enabled:
            providers_used.append('GNews')

        if not newsapi_enabled and not gnews_enabled:
            return {'status': 'disabled', 'reason': 'external_providers_disabled'}

        # Whether to synthesize mock data when no providers are available
        use_mock = False

        # Debug presence of keys (do NOT log secrets)
        try:
            logger.debug('fetch_external_news: NEWS_API_KEY present=%s GNEWS_API_KEY present=%s DJANGO_SETTINGS_MODULE=%s',
                         bool(news_api_key), bool(gnews_api_key), os.environ.get('DJANGO_SETTINGS_MODULE'))
        except Exception:
            pass

        # Ensure DB connection healthy before doing network-heavy work (only once per task).
        # Do not close the active connection here: pytest-django and PostgreSQL wrap
        # these service tests in transactions, and closing that connection aborts the
        # surrounding test transaction.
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

        # If no providers configured, do not silently skip in production.
        if not providers_used:
            msg = 'No API keys configured. Please set NEWS_API_KEY or GNEWS_API_KEY in .env'
            logger.error(msg, extra={'task': 'fetch_external_news', 'providers': providers_used})
            # In DEBUG, fall back to lightweight mock data for local development.
            use_mock = bool(getattr(settings, 'DEBUG', False))
            if use_mock:
                logger.warning('DEBUG mode: falling back to mock news data', extra={'task': 'fetch_external_news'})
            else:
                return {'status': 'no_api_keys', 'message': msg}
        else:
            logger.info('Starting external news fetch', extra={'task': 'fetch_external_news', 'providers': providers_used})
            try:
                structured_log('info', 'LIVE_NEWS_TASK_ENTER', task='fetch_external_news', providers=providers_used)
            except Exception:
                pass

        category_map = {
            'technology': 'technology',
            'sports': 'sports',
            'business': 'business',
            'entertainment': 'entertainment',
            'health': 'health',
            'science': 'science',
        }

        total_fetched = 0
        total_skipped = 0
        total_failed = 0
        total_created = 0
        total_updated = 0

        # Helper exception to indicate transient errors that should trigger a retry
        class _RetryableError(Exception):
            pass

        def fetch_from_newsapi(api_key: str, api_category: str) -> list:
            """Fetch and normalize articles from NewsAPI for a single category.

            Returns a list of normalized items. Raises _RetryableError on transient (retryable)
            errors such as network failures or 5xx responses. Returns empty list for 4xx
            and 429 (rate-limit) without raising.
            """
            try:
                from apps.articles.providers.newsapi import fetch_top_headlines

                result = fetch_top_headlines(
                    api_key,
                    api_category,
                    retryable_error_cls=_RetryableError,
                )
                items = result.get('items', []) or []
                status = result.get('status_code')
                normalized = [_normalize_newsapi_item(i) for i in items]
                if result.get('rate_limited'):
                    return []
                if result.get('status') in {'client_error', 'skipped'}:
                    return []
                try:
                    EXTERNAL_API_SUCCESS.labels(integration='newsapi').inc()
                except Exception:
                    pass
                structured_log('info', 'provider_success', provider='newsapi', category=api_category, articles=len(normalized))
                try:
                    structured_log('info', 'LIVE_NEWS_FETCH_SUMMARY', provider='newsapi', status_code=status, response_count=len(normalized), sample=(normalized[0] if normalized else None))
                except Exception:
                    pass
                return normalized
            except _RetryableError:
                try:
                    EXTERNAL_API_FAILURE.labels(integration='newsapi').inc()
                except Exception:
                    pass
                raise
            except RequestException as exc:
                resp_obj = getattr(exc, 'response', None)
                status = getattr(resp_obj, 'status_code', None)
                if status == 429:
                    logger.warning('Rate limit hit for provider NewsAPI', extra={'task': 'fetch_external_news', 'provider': 'newsapi', 'category': api_category, 'status': 429})
                    return []
                # Timeout / network errors / DNS etc -> retryable
                try:
                    EXTERNAL_API_FAILURE.labels(integration='newsapi').inc()
                except Exception:
                    pass
                logger.exception('NewsAPI request exception', extra={'task': 'fetch_external_news', 'provider': 'newsapi', 'category': api_category, 'error': str(exc)})
                raise _RetryableError(exc)

        def fetch_from_gnews(api_key: str, api_category: str) -> list:
            """Fetch and normalize articles from GNews for a single category.

            Same semantics as fetch_from_newsapi.
            """
            try:
                from apps.articles.providers.gnews import fetch_top_headlines

                result = fetch_top_headlines(
                    api_key,
                    api_category,
                    retryable_error_cls=_RetryableError,
                )
                items = result.get('items', []) or []
                status = result.get('status_code')
                normalized = [_normalize_gnews_item(i) for i in items]
                if result.get('rate_limited'):
                    return []
                if result.get('status') in {'client_error', 'skipped'}:
                    return []
                try:
                    EXTERNAL_API_SUCCESS.labels(integration='gnews').inc()
                except Exception:
                    pass
                structured_log('info', 'provider_success', provider='gnews', category=api_category, articles=len(normalized))
                try:
                    structured_log('info', 'LIVE_NEWS_FETCH_SUMMARY', provider='gnews', status_code=status, response_count=len(normalized), sample=(normalized[0] if normalized else None))
                except Exception:
                    pass
                return normalized
            except _RetryableError:
                try:
                    EXTERNAL_API_FAILURE.labels(integration='gnews').inc()
                except Exception:
                    pass
                raise
            except requests.RequestException as exc:
                resp_obj = getattr(exc, 'response', None)
                status = getattr(resp_obj, 'status_code', None)
                if status == 429:
                    logger.warning('Rate limit hit for provider GNews', extra={'task': 'fetch_external_news', 'provider': 'gnews', 'category': api_category, 'status': 429})
                    return []
                try:
                    EXTERNAL_API_FAILURE.labels(integration='gnews').inc()
                except Exception:
                    pass
                logger.exception('GNews request exception', extra={'task': 'fetch_external_news', 'provider': 'gnews', 'category': api_category, 'error': str(exc)})
                raise _RetryableError(exc)

        try:
            # Prepare category objects up-front and cache them to avoid repeated DB hits.
            slugs_needed = set(category_map.values()) | {'general', 'politics'}
            categories_cache: dict[str, 'Category'] = {}

            # Bulk fetch existing categories
            existing = Category.objects.filter(slug__in=list(slugs_needed))
            for c in existing:
                categories_cache[c.slug] = c

            # Ensure all required categories exist (idempotent)
            for slug in slugs_needed:
                if slug in categories_cache:
                    continue
                defaults = {
                    'name': slug.replace('-', ' ').title(),
                    'is_active': True,
                }
                obj, created = Category.objects.get_or_create(slug=slug, defaults=defaults)
                categories_cache[slug] = obj
                if created:
                    logger.info('Category auto-created: %s', slug, extra={'task': 'fetch_external_news'})

            # Define providers in preferred order
            providers = [
                {'name': 'newsapi', 'fn': fetch_from_newsapi, 'key': news_api_key if newsapi_enabled else None},
                {'name': 'gnews', 'fn': fetch_from_gnews, 'key': gnews_api_key if gnews_enabled else None},
            ]

            for api_category, our_slug in category_map.items():
                category = categories_cache.get(our_slug) or categories_cache.get('general')
                normalized_items: list = []

                # Mock path for local development
                if use_mock:
                    from datetime import datetime

                    def _mock_item(source_name):
                        return {
                            'title': f'Sample {api_category} headline',
                            'description': f'Dev mock description for {api_category}',
                            'content': f'Mock content for {api_category}',
                            'urlToImage': '',
                            'url': f'https://example.com/{api_category}/mock-1',
                            'source': {'name': source_name},
                            'publishedAt': datetime.utcnow().isoformat() + 'Z',
                        }

                    normalized_items.extend([_normalize_newsapi_item(_mock_item('MockNews')),
                                             _normalize_gnews_item(_mock_item('MockGNews'))])
                else:
                    # Try providers in order, stop when we get data
                    provider_success = None
                    for prov in providers:
                        if not prov.get('key'):
                            continue
                        try:
                            items = prov['fn'](prov['key'], api_category)
                            # small delay to avoid spamming multiple providers
                            try:
                                import time
                                time.sleep(1)
                            except Exception:
                                pass

                            if items:
                                normalized_items = items
                                provider_success = prov['name']
                                break
                            else:
                                # provider returned no items (could be 0 results or rate-limited)
                                structured_log('info', 'provider_no_items', provider=prov['name'], category=api_category)
                                continue
                        except _RetryableError as exc:
                            # transient error -> retry the whole task
                            structured_log('warning', 'provider_retryable_error', provider=prov['name'], category=api_category, error=str(exc))
                            raise task_self.retry(exc=exc)
                        except Exception as exc:
                            # Non-retryable unexpected error for this provider -> log and continue
                            logger.exception('Provider %s failed for category %s: %s', prov['name'], api_category, exc)
                            structured_log('error', 'provider_unexpected_error', provider=prov['name'], category=api_category, error=str(exc))
                            continue

                    if provider_success:
                        providers_used.append(provider_success)
                    else:
                        # All providers attempted for this category and none returned data
                        logger.warning('All providers failed or returned no data for category %s', api_category, extra={'task': 'fetch_external_news'})

                # Persist whatever normalized items we have (may be empty)
                fetched, skipped, failed, created, updated = _persist_normalized_items(normalized_items, category, categories_cache, db_connection_initialized=True)
                total_fetched += fetched
                total_skipped += skipped
                total_failed += failed
                total_created += created
                total_updated += updated

            ArticleService.invalidate_feed_cache()
            logger.info('External news fetch complete', extra={
                'task': 'fetch_external_news',
                'providers': providers_used,
                'fetched': total_fetched,
                'skipped': total_skipped,
                'failed': total_failed,
                'created_count': total_created,
                'updated': total_updated,
            })

        except _RetryableError as exc:
            # Bubble transient errors up to Celery retry
            logger.exception('Transient error during external fetch: %s', exc)
            raise task_self.retry(exc=exc)

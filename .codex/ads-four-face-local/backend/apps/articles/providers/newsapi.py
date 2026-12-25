from __future__ import annotations

import logging
from typing import Type

from requests.exceptions import RequestException

from apps.articles import http_client
from apps.articles.providers.registry import ProviderResult

logger = logging.getLogger(__name__)


def fetch_top_headlines(
    api_key: str,
    api_category: str,
    *,
    retryable_error_cls: Type[Exception] = RuntimeError,
    timeout: int = 8,
) -> ProviderResult:
    """Fetch raw NewsAPI top-headline articles for a single category."""
    if not api_key:
        return {
            'provider': 'newsapi',
            'status': 'skipped',
            'items': [],
            'error': None,
            'rate_limited': False,
        }

    try:
        resp = http_client.get(
            'https://newsapi.org/v2/top-headlines',
            params={
                'category': api_category,
                'language': 'en',
                'pageSize': 10,
                'apiKey': api_key,
            },
            timeout=timeout,
        )
        status = getattr(resp, 'status_code', None)
        if status == 429:
            logger.warning(
                'Rate limit hit for provider NewsAPI',
                extra={'task': 'fetch_external_news', 'provider': 'newsapi', 'category': api_category, 'status': 429},
            )
            return {
                'provider': 'newsapi',
                'status': 'rate_limited',
                'items': [],
                'error': None,
                'rate_limited': True,
                'status_code': status,
            }
        if status and 400 <= status < 500:
            logger.error(
                'NewsAPI returned 4xx; skipping provider',
                extra={
                    'task': 'fetch_external_news',
                    'provider': 'newsapi',
                    'category': api_category,
                    'status': status,
                    'body': getattr(resp, 'text', ''),
                },
            )
            return {
                'provider': 'newsapi',
                'status': 'client_error',
                'items': [],
                'error': getattr(resp, 'text', ''),
                'rate_limited': False,
                'status_code': status,
            }
        if status and 500 <= status < 600:
            raise retryable_error_cls(f'NewsAPI 5xx status {status}')

        resp.raise_for_status()
        items = resp.json().get('articles', []) or []
        return {
            'provider': 'newsapi',
            'status': 'success',
            'items': items,
            'error': None,
            'rate_limited': False,
            'status_code': status,
        }
    except RequestException as exc:
        resp_obj = getattr(exc, 'response', None)
        status = getattr(resp_obj, 'status_code', None)
        if status == 429:
            logger.warning(
                'Rate limit hit for provider NewsAPI',
                extra={'task': 'fetch_external_news', 'provider': 'newsapi', 'category': api_category, 'status': 429},
            )
            return {
                'provider': 'newsapi',
                'status': 'rate_limited',
                'items': [],
                'error': str(exc),
                'rate_limited': True,
                'status_code': status,
            }
        logger.exception(
            'NewsAPI request exception',
            extra={'task': 'fetch_external_news', 'provider': 'newsapi', 'category': api_category, 'error': str(exc)},
        )
        raise retryable_error_cls(exc)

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
    """Fetch raw GNews top-headline articles for a single category."""
    if not api_key:
        return {
            'provider': 'gnews',
            'status': 'skipped',
            'items': [],
            'error': None,
            'rate_limited': False,
        }

    try:
        resp = http_client.get(
            'https://gnews.io/api/v4/top-headlines',
            params={
                'topic': api_category,
                'lang': 'en',
                'max': 10,
                'token': api_key,
            },
            timeout=timeout,
        )
        status = getattr(resp, 'status_code', None)
        if status == 429:
            logger.warning(
                'Rate limit hit for provider GNews',
                extra={'task': 'fetch_external_news', 'provider': 'gnews', 'category': api_category, 'status': 429},
            )
            return {
                'provider': 'gnews',
                'status': 'rate_limited',
                'items': [],
                'error': None,
                'rate_limited': True,
                'status_code': status,
            }
        if status and 400 <= status < 500:
            logger.error(
                'GNews returned 4xx; skipping provider',
                extra={
                    'task': 'fetch_external_news',
                    'provider': 'gnews',
                    'category': api_category,
                    'status': status,
                    'body': getattr(resp, 'text', ''),
                },
            )
            return {
                'provider': 'gnews',
                'status': 'client_error',
                'items': [],
                'error': getattr(resp, 'text', ''),
                'rate_limited': False,
                'status_code': status,
            }
        if status and 500 <= status < 600:
            raise retryable_error_cls(f'GNews 5xx status {status}')

        resp.raise_for_status()
        items = resp.json().get('articles', []) or []
        return {
            'provider': 'gnews',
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
                'Rate limit hit for provider GNews',
                extra={'task': 'fetch_external_news', 'provider': 'gnews', 'category': api_category, 'status': 429},
            )
            return {
                'provider': 'gnews',
                'status': 'rate_limited',
                'items': [],
                'error': str(exc),
                'rate_limited': True,
                'status_code': status,
            }
        logger.exception(
            'GNews request exception',
            extra={'task': 'fetch_external_news', 'provider': 'gnews', 'category': api_category, 'error': str(exc)},
        )
        raise retryable_error_cls(exc)

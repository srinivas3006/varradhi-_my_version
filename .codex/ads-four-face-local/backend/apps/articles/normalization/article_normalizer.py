from __future__ import annotations

from typing import Any, TypedDict

from .validators import (
    normalize_language,
    normalize_source_name,
    normalize_thumbnail_url,
    normalize_url,
    parse_provider_datetime,
    safe_dict,
    safe_str,
)


class NormalizedArticle(TypedDict, total=False):
    title: str
    summary: str
    source_url: str
    source_name: str
    category: str | None
    language: str
    thumbnail_url: str
    published_at: Any
    author_name: str
    provider: str
    is_breaking: bool
    priority_score: float
    metadata: dict[str, Any]


def normalize_newsapi_item(item: dict) -> dict:
    """Normalize NewsAPI v2 items into the legacy ingestion item shape."""
    if not isinstance(item, dict):
        return {}
    source = safe_dict(item.get('source'))
    return {
        'title': safe_str(item.get('title')),
        'description': safe_str(item.get('description')),
        'content': safe_str(item.get('content')),
        'urlToImage': normalize_thumbnail_url(item.get('urlToImage')),
        'url': normalize_url(item.get('url')),
        'source': {'name': normalize_source_name(source.get('name'))},
        'publishedAt': safe_str(item.get('publishedAt')),
    }


def normalize_gnews_item(item: dict) -> dict:
    """Normalize GNews items into the legacy ingestion item shape."""
    if not isinstance(item, dict):
        return {}
    source = safe_dict(item.get('source'))
    return {
        'title': safe_str(item.get('title')),
        'description': safe_str(item.get('description')),
        'content': safe_str(item.get('content')),
        'urlToImage': normalize_thumbnail_url(item.get('image') or item.get('urlToImage')),
        'url': normalize_url(item.get('url')),
        'source': {'name': normalize_source_name(source.get('name'))},
        'publishedAt': safe_str(item.get('publishedAt') or item.get('published_at')),
    }


def parse_article_datetime(value: Any):
    return parse_provider_datetime(value)


def to_normalized_article_contract(item: dict) -> NormalizedArticle:
    """Expose the canonical article contract without changing legacy persistence inputs."""
    item = item if isinstance(item, dict) else {}
    source = safe_dict(item.get('source'))
    return {
        'title': safe_str(item.get('title') or item.get('headline')),
        'summary': safe_str(item.get('summary') or item.get('description')),
        'source_url': normalize_url(item.get('source_url') or item.get('url') or item.get('link')),
        'source_name': normalize_source_name(item.get('source_name') or source.get('name') or item.get('_source')),
        'category': item.get('category'),
        'language': normalize_language(item.get('language')),
        'thumbnail_url': normalize_thumbnail_url(item.get('thumbnail_url') or item.get('urlToImage')),
        'published_at': parse_provider_datetime(item.get('published_at') or item.get('publishedAt') or item.get('published')),
        'author_name': safe_str(item.get('author') or item.get('author_name')),
        'provider': safe_str(item.get('provider') or item.get('_source')),
        'is_breaking': bool(item.get('is_breaking')),
        'priority_score': float(item.get('priority_score') or 0.0),
        'metadata': safe_dict(item.get('metadata')),
    }

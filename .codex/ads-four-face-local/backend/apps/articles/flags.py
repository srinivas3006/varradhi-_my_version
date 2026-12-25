from datetime import timedelta
from django.utils import timezone
from apps.core.utils.logging import structured_log
from django.conf import settings
from functools import lru_cache
import json


BREAKING_KEYWORDS = [
    'breaking', 'live', 'urgent', 'alert', 'just in', 'developing', 'cms', 'pm', 'విజ్ఞప్తి'
]


def _title_contains_breaking(title: str) -> bool:
    if not title:
        return False
    t = title.lower()
    # include some non-ASCII keywords explicitly
    kws = ['breaking', 'live', 'urgent', 'cms', 'pm', 'election', 'accident', 'war', 'cyclone', 'fire', 'death', 'arrest', 'attack', 'రేవంత్', 'కోర్టు']
    for k in kws:
        if k in t:
            return True
    return any(k in t for k in BREAKING_KEYWORDS)

FEATURED_KEYWORDS = [
    'exclusive', 'top story', 'special report', 'featured'
]


def _title_contains_featured(title: str) -> bool:
    if not title:
        return False
    t = title.lower()
    return any(k in t for k in FEATURED_KEYWORDS)


def _resolve_article_flags_impl(article_data: dict) -> dict:
    """Core flag resolver implementation (extracted for caching wrapper)."""
    title = (article_data.get('title') or '')
    provider_breaking = bool(article_data.get('breaking') or article_data.get('is_breaking') or False)
    provider_featured = bool(article_data.get('featured') or article_data.get('is_featured') or False)
    provider_top_headline = bool(article_data.get('top_headline') or article_data.get('topHeadline') or False)
    popularity = article_data.get('popularity') or article_data.get('popularity_score') or 0

    # Normalize popularity to 0..1 float when possible
    pop_float = 0.0
    try:
        pop_float = float(popularity)
        if pop_float > 1.0:
            pop_float = min(1.0, pop_float / 100.0)
    except Exception:
        pop_float = 0.0

    priority_score = int(round(pop_float * 100))

    breaking_reasons = []
    featured_reasons = []

    # Breaking rules
    is_breaking = False
    if provider_breaking:
        is_breaking = True
        breaking_reasons.append('provider_breaking')
    if _title_contains_breaking(title):
        is_breaking = True
        breaking_reasons.append('title_keyword')

    # Recent published boost for breaking: within 2 hours
    try:
        pub = article_data.get('published_at')
        pub_dt = None
        if pub:
            if isinstance(pub, str):
                from django.utils.dateparse import parse_datetime
                pub_dt = parse_datetime(pub)
            else:
                pub_dt = pub
        if pub_dt:
            now = timezone.now()
            if now - pub_dt <= timedelta(hours=2):
                is_breaking = True
                breaking_reasons.append('recent_published')
    except Exception:
        pub_dt = None

    # Featured rules
    is_featured = False
    if provider_featured or provider_top_headline:
        is_featured = True
        featured_reasons.append('provider_featured')
    if _title_contains_featured(title):
        is_featured = True
        featured_reasons.append('title_keyword')
    try:
        if pop_float >= 0.6:
            is_featured = True
            featured_reasons.append('popularity_high')
        elif pop_float >= 0.4 and pub_dt:
            now = timezone.now()
            if now - pub_dt <= timedelta(hours=24):
                is_featured = True
                featured_reasons.append('popularity_recent')
    except Exception:
        pass

    # Additional hints in metadata / flags
    try:
        meta = article_data.get('metadata') or {}
        if isinstance(meta, dict):
            if meta.get('homepage') or meta.get('editorial'):
                is_featured = True
                featured_reasons.append('metadata_editorial')
            if meta.get('breaking'):
                is_breaking = True
                breaking_reasons.append('metadata_breaking')
    except Exception:
        pass

    # Heuristic: presence of a thumbnail for recent articles is likely featured
    try:
        thumb = article_data.get('thumbnail_url') or article_data.get('urlToImage') or article_data.get('image')
        if thumb and pub_dt:
            now = timezone.now()
            if now - pub_dt <= timedelta(hours=72):
                is_featured = True
                featured_reasons.append('has_thumbnail')
                if priority_score < 40:
                    priority_score = max(priority_score, 40)
    except Exception:
        pass

    # Heuristic: long summaries/content often indicate editorial/feature pieces
    try:
        summary = (article_data.get('summary') or '')
        content = (article_data.get('content') or '')
        long_text = summary + '\n' + content
        if len(long_text) > 500 and pub_dt:
            is_featured = True
            featured_reasons.append('long_text')
            if priority_score < 50:
                priority_score = max(priority_score, 50)
    except Exception:
        pass

    try:
        if int(priority_score) >= 5:
            is_breaking = True
            breaking_reasons.append('priority_score')
    except Exception:
        pass

    try:
        if len(title or '') > 35:
            is_featured = True
            featured_reasons.append('title_length')
        if pub_dt:
            now = timezone.now()
            if now - pub_dt <= timedelta(hours=24):
                is_featured = True
                featured_reasons.append('recent_24h')
        if (article_data.get('summary') or '').strip():
            is_featured = True
            featured_reasons.append('has_summary')
        cat = (article_data.get('category') or '')
        if cat and str(cat).lower() in ('politics', 'sports', 'business', 'entertainment', 'technology', 'regional'):
            is_featured = True
            featured_reasons.append('category_match')
    except Exception:
        pass

    # Log result for diagnostics (shipped at INFO; callers may gate)
    try:
        if getattr(settings, 'RSS_VERBOSE_LOGGING', False):
            structured_log('debug', 'RSS_FLAG_RESULT', title=title, priority_score=priority_score, is_featured=is_featured, is_breaking=is_breaking, breaking_reason=breaking_reasons or None, featured_reason=featured_reasons or None)
    except Exception:
        pass

    return {
        'is_featured': bool(is_featured),
        'is_breaking': bool(is_breaking),
        'priority_score': int(priority_score),
    }


@lru_cache(maxsize=4096)
def _resolve_article_flags_cached(key: str) -> dict:
    """Cached wrapper accepting a JSON-serialized key."""
    try:
        params = json.loads(key)
    except Exception:
        params = {}
    # Reconstruct minimal article_data dict expected by impl
    article_data = {
        'title': params.get('title'),
        'published_at': params.get('published_at'),
        'breaking': params.get('breaking'),
        'featured': params.get('featured'),
        'top_headline': params.get('top_headline'),
        'popularity': params.get('popularity'),
        'metadata': params.get('metadata'),
        'thumbnail_url': params.get('thumbnail_url'),
        'summary': params.get('summary'),
        'content': params.get('content'),
        'category': params.get('category'),
    }
    return _resolve_article_flags_impl(article_data)


def resolve_article_flags(article_data: dict) -> dict:
    """Cached entrypoint for flag resolution.

    Builds a compact JSON key from relevant fields and delegates to cached impl.
    """
    try:
        key_obj = {
            'title': (article_data.get('title') or ''),
            'published_at': (article_data.get('published_at') or ''),
            'breaking': bool(article_data.get('breaking') or article_data.get('is_breaking') or False),
            'featured': bool(article_data.get('featured') or article_data.get('is_featured') or False),
            'top_headline': bool(article_data.get('top_headline') or article_data.get('topHeadline') or False),
            'popularity': article_data.get('popularity') or article_data.get('popularity_score') or 0,
            'metadata': article_data.get('metadata') or {},
            'thumbnail_url': bool(article_data.get('thumbnail_url') or article_data.get('urlToImage') or article_data.get('image')),
            'summary': (article_data.get('summary') or '')[:500],
            'content': (article_data.get('content') or '')[:500],
            'category': (article_data.get('category') or '')
        }
        key = json.dumps(key_obj, sort_keys=True, default=str)
    except Exception:
        key = '{}'
    return _resolve_article_flags_cached(key)


# Backwards compat: keep compute_article_flags name
def compute_article_flags(article_data: dict) -> dict:
    res = resolve_article_flags(article_data)
    return {'is_featured': res.get('is_featured', False), 'is_breaking': res.get('is_breaking', False)}


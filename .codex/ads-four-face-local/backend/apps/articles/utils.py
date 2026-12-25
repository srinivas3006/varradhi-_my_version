"""Utility helpers for apps.articles.

Currently contains helpers for normalizing location_tags to ensure we never
persist nulls into JSONField columns backed by a NOT NULL constraint.
"""
from __future__ import annotations

from typing import Any


def normalize_location_tags(value: Any) -> list:
    """Normalize various incoming shapes into a safe list for `location_tags`.

    Rules:
    - None -> []
    - list -> preserve (ensure list of strings)
    - str -> return [str]
    - other types -> []
    """
    if value is None:
        return []
    if isinstance(value, list):
        # ensure all elements are strings and dedupe while preserving order
        out = []
        seen = set()
        for v in value:
            if v is None:
                continue
            try:
                s = str(v).strip()
            except Exception:
                continue
            if not s:
                continue
            if s in seen:
                continue
            seen.add(s)
            out.append(s)
        return out
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    try:
        # best-effort: coerce other iterables to list of strings
        iter(value)
    except Exception:
        return []
    try:
        out = []
        for x in list(value):
            if x is None:
                continue
            try:
                s = str(x).strip()
            except Exception:
                continue
            if not s:
                continue
            out.append(s)
        return out
    except Exception:
        return []
"""Utility helpers for article ingestion: URL normalization and date parsing.

These are small, robust helpers used by Celery ingestion tasks and services.
"""
import datetime
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
from functools import lru_cache

from django.utils import timezone

try:
    from dateutil import parser as _date_parser
except Exception:  # pragma: no cover - dateutil should be available in most envs
    _date_parser = None

# Hot-path verbosity flags (used to gate debug structured logs)
try:
    from django.conf import settings as _dj_settings
    # Prefer new name `RSS_VERBOSE_LOGGING` but fallback to older `RSS_VERBOSE_LOGS`
    RSS_VERBOSE = bool(getattr(_dj_settings, 'RSS_VERBOSE_LOGGING', getattr(_dj_settings, 'RSS_VERBOSE_LOGS', False)))
    DEBUG = bool(getattr(_dj_settings, 'DEBUG', False))
except Exception:
    RSS_VERBOSE = False
    DEBUG = False


def _maybe_structured_log(level: str, message: str, **kwargs):
    """Invoke structured_log only when verbose debug flags are enabled."""
    if not (DEBUG and RSS_VERBOSE):
        return
    try:
        from apps.core.utils.logging import structured_log
        structured_log(level, message, **kwargs)
    except Exception:
        pass


def normalize_url(url: str) -> str:
    """Normalize a URL for deduplication.

    - Strips surrounding whitespace
    - Lowercases host and removes leading 'www.'
    - Removes tracking query params (utm_*, fbclid, gclid, etc.)
    - Strips trailing slash from path
    - Reconstructs a canonical URL
    """
    if not url:
        return ''

    url = url.strip()
    try:
        p = urlparse(url)
    except Exception:
        return url

    scheme = p.scheme or 'http'
    netloc = (p.netloc or '').lower()
    if netloc.startswith('www.'):
        netloc = netloc[4:]

    # remove default ports
    if netloc.endswith(':80') and scheme == 'http':
        netloc = netloc[:-3]
    if netloc.endswith(':443') and scheme == 'https':
        netloc = netloc[:-4]

    path = (p.path or '').rstrip('/')

    # filter query params
    try:
        q = parse_qsl(p.query, keep_blank_values=True)
    except Exception:
        q = []

    drop_prefixes = ('utm_',)
    drop_keys = {'fbclid', 'gclid', 'mc_cid', 'mc_eid', 'ref', 'ref_src'}
    keep = []
    for k, v in q:
        if any(k.startswith(pref) for pref in drop_prefixes):
            continue
        if k in drop_keys:
            continue
        keep.append((k, v))

    query = urlencode(keep, doseq=True)

    normalized = urlunparse((scheme, netloc, path, p.params or '', query, ''))
    return normalized


def parse_published_date(value) -> 'datetime.datetime':
    """Parse a published date string using dateutil where available.

    Returns a timezone-aware datetime in Django's default timezone.
    Falls back to timezone.now() when parsing fails or value is falsy.
    """
    if not value:
        return timezone.now()

    # If it's already a datetime, coerce timezone
    try:
        import datetime
        if isinstance(value, datetime.datetime):
            dt = value
            if dt.tzinfo is None:
                return timezone.make_aware(dt, timezone.get_default_timezone())
            return dt.astimezone(timezone.get_default_timezone())
    except Exception:
        pass

    if _date_parser is None:
        return timezone.now()

    try:
        dt = _date_parser.parse(value)
        if dt is None:
            return timezone.now()
        if dt.tzinfo is None:
            dt = timezone.make_aware(dt, timezone.get_default_timezone())
        else:
            dt = dt.astimezone(timezone.get_default_timezone())
        return dt
    except Exception:
        return timezone.now()


def normalize_category(raw: str) -> str:
    """Normalize category names from external APIs into our canonical slugs.

    Maps common variants to our internal slugs and falls back to 'general'.
    """
    if not raw:
        return 'general'

    s = (raw or '').strip().lower()
    mapping = {
        'tech': 'technology',
        'technology': 'technology',
        'biz': 'business',
        'business': 'business',
        'entertainment': 'entertainment',
        'sports': 'sports',
        'health': 'health',
        'science': 'science',
        'general': 'general',
    }

    return mapping.get(s, 'general')


def classify_category_by_keywords(text: str) -> str:
    """Return a category slug based on presence of keywords in the given text.

    If no keyword matches, returns 'general'. Matching is case-insensitive.
    """
    if not text:
        return 'general'

    t = text.lower()

    keyword_map = {
        'politics': [
            'election', 'government', 'minister', 'parliament', 'vote',
            'senate', 'congress', 'president', 'politic', 'campaign', 'cabinet'
        ],
    }

    for slug, keywords in keyword_map.items():
        for kw in keywords:
            if kw in t:
                return slug

    return 'general'


def _resolve_category_slug_impl(title: str | None = None, source_name: str | None = None, feed_name: str | None = None, url: str | None = None) -> str:
    """Infer a category slug from title, source, feed name, or URL path.

    Returns one of: politics, sports, business, entertainment, technology, regional, general
    """
    # Prefer explicit feed name and source cues
    try:
        t = (title or '')
        s = (source_name or '')
        f = (feed_name or '')
        u = (url or '')
        combined = ' '.join([t, s, f, u]).lower()
    except Exception:
        combined = ''

    # Log input for diagnostics
    try:
        _maybe_structured_log('debug', 'RSS_CATEGORY_INPUT', title=title, source=source_name, feed=feed_name, url=url)
    except Exception:
        pass

    # URL path heuristics
    try:
        if u:
            from urllib.parse import urlparse
            p = urlparse(u)
            path = (p.path or '').lower()
            if '/sports/' in path or path.startswith('/sports') or 'cricket' in path:
                return 'sports'
            if '/movie/' in path or '/movies/' in path or '/entertainment/' in path:
                return 'entertainment'
            if '/business/' in path or '/economy/' in path:
                return 'business'
            if '/tech/' in path or '/technology/' in path or '/gadgets/' in path:
                return 'technology'
            if '/polit' in path or '/election' in path:
                return 'politics'
    except Exception:
        pass
    # Keyword mapping over combined text (improved lists)
    try:
        # log combined text keywords hit
        kws_matched = []
        sports_kw = ['cricket', 'ipl', 'football', 'fifa', 'tennis', 'match', 'player', 'hardik', 'dhoni']
        politics_kw = ['cm', 'pm', 'minister', 'revanth', 'modi', 'government', 'congress', 'bjp']
        business_kw = ['market', 'rupee', 'stock', 'crude', 'finance', 'economy', 'company']
        entertainment_kw = ['movie', 'actor', 'actress', 'ott', 'trailer', 'chiranjeevi']
        technology_kw = ['software', 'google', 'apple', 'tech']
        health_kw = ['hospital', 'disease', 'covid', 'medical', 'health']

        import re
        lc = combined
        def _has_word(word):
            try:
                return re.search(r"\b" + re.escape(word) + r"\b", lc) is not None
            except Exception:
                return word in lc

        if any(_has_word(k) for k in sports_kw):
            kws_matched = [k for k in sports_kw if _has_word(k)]
            try:
                _maybe_structured_log('debug', 'RSS_CATEGORY_KEYWORDS', title=title, matched=kws_matched, category='sports')
            except Exception:
                pass
            return 'sports'

        if any(k in lc for k in politics_kw):
            kws_matched = [k for k in politics_kw if k in lc]
            try:
                _maybe_structured_log('debug', 'RSS_CATEGORY_KEYWORDS', title=title, matched=kws_matched, category='politics')
            except Exception:
                pass
            return 'politics'

        if any(k in lc for k in business_kw):
            kws_matched = [k for k in business_kw if k in lc]
            try:
                _maybe_structured_log('debug', 'RSS_CATEGORY_KEYWORDS', title=title, matched=kws_matched, category='business')
            except Exception:
                pass
            return 'business'

        if any(k in lc for k in entertainment_kw):
            kws_matched = [k for k in entertainment_kw if k in lc]
            try:
                _maybe_structured_log('debug', 'RSS_CATEGORY_KEYWORDS', title=title, matched=kws_matched, category='entertainment')
            except Exception:
                pass
            return 'entertainment'

        if any(_has_word(k) for k in technology_kw):
            kws_matched = [k for k in technology_kw if _has_word(k)]
            try:
                _maybe_structured_log('debug', 'RSS_CATEGORY_KEYWORDS', title=title, matched=kws_matched, category='technology')
            except Exception:
                pass
            return 'technology'

        if any(k in lc for k in health_kw):
            kws_matched = [k for k in health_kw if k in lc]
            try:
                _maybe_structured_log('debug', 'RSS_CATEGORY_KEYWORDS', title=title, matched=kws_matched, category='health')
            except Exception:
                pass
            return 'health'

    except Exception:
        pass

    # No matches -> fall back to general
    try:
        _maybe_structured_log('debug', 'RSS_CATEGORY_RESOLVED', title=title, resolved='general')
    except Exception:
        pass
    return 'general'


# Cache category slug resolution to avoid repeated expensive text work
@lru_cache(maxsize=4096)
def resolve_category_slug(title: str | None = None, source_name: str | None = None, feed_name: str | None = None, url: str | None = None) -> str:
    try:
        return _resolve_category_slug_impl(title, source_name, feed_name, url)
    except Exception:
        return 'general'


def sanitize_article_data(data: dict) -> dict:
    """Sanitize incoming normalized article dict.

    - Strip whitespace from strings
    - Ensure required keys exist with safe defaults
    - Do not silently truncate large fields; caller may decide to trim
    Returns a new dict with sanitized values.
    """
    out = {}
    def _s(k, default=''):
        v = data.get(k, default)
        if v is None:
            return default
        if isinstance(v, str):
            return v.strip()
        return v

    out['title'] = _s('title', 'Untitled')
    out['summary'] = _s('summary', '')
    out['content'] = _s('content', '')
    out['thumbnail_url'] = _s('thumbnail_url', '')
    out['source_url'] = _s('source_url', '')
    out['source_name'] = _s('source_name', '')
    out['provider'] = _s('provider', '')
    out['language'] = _s('language', 'en')
    out['published_at'] = data.get('published_at')
    return out


@lru_cache(maxsize=4096)
def resolve_provider(source_url: str | None) -> str:
    """Resolve a compact provider key from a URL.

    Examples:
    - https://www.tv9telugu.com/... -> tv9telugu
    - https://www.sakshi.com/... -> sakshi
    Falls back to the hostname (without www) when no known provider matches.
    Returns empty string when source_url falsy.
    """
    if not source_url:
        return ''
    try:
        p = urlparse(source_url)
        host = (p.netloc or '').lower()
        if host.startswith('www.'):
            host = host[4:]
    except Exception:
        host = (source_url or '').lower()

    # Provider canonical mapping for known feeds
    provider_map = {
        'tv9telugu.com': 'tv9telugu',
        'sakshi.com': 'sakshi',
        'ntvtelugu.com': 'ntvtelugu',
        'telanganatoday.com': 'telanganatoday',
        'eenadu.net': 'eenadu',
    }

    for key, val in provider_map.items():
        if key in host:
            return val

    # Fallback to the hostname (strip port)
    try:
        # remove possible port
        return host.split(':')[0]
    except Exception:
        return host or ''



def extract_first_image(html: str) -> str | None:
    """Return the first <img src=> found in the given HTML string using BeautifulSoup.

    Returns None when no image found or when BeautifulSoup is unavailable.
    """
    if not html:
        return None
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return None
    try:
        soup = BeautifulSoup(html, "html.parser")
        img = soup.find('img')
        if img:
            return img.get('src')
    except Exception:
        return None
    return None


def extract_thumbnail(item: dict, content_html: str | None = None, allow_fetch: bool = True) -> tuple[str | None, str | None]:
    """Centralized thumbnail extraction.

    Returns a tuple `(thumbnail_url, source)` where `source` is one of:
    media_content, media_thumbnail, enclosure, item_image, og_image, img_tag, fallback
    or (None, None) when nothing found.

    This is best-effort and never raises; callers should treat results as optional.
    """
    def _safe_get_list_of_dicts(val):
        # feedparser sometimes exposes objects with attribute access; handle both
        try:
            if isinstance(val, list) and val:
                return list(val)
            if hasattr(val, 'items'):
                return [dict(val)]
        except Exception:
            pass
        return []

    # 1) media_content
    try:
        mc = item.get('media_content') or item.get('mediaContents') or None
        if mc:
            for m in _safe_get_list_of_dicts(mc):
                url = m.get('url') or m.get('href')
                if url:
                    try:
                        _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='media_content')
                    except Exception:
                        pass
                    return url, 'media_content'
    except Exception:
        pass

    # 2) media_thumbnail
    try:
        mt = item.get('media_thumbnail') or item.get('mediaThumbnails') or None
        if mt:
            for m in _safe_get_list_of_dicts(mt):
                url = m.get('url') or m.get('href')
                if url:
                    try:
                        _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='media_thumbnail')
                    except Exception:
                        pass
                    return url, 'media_thumbnail'
    except Exception:
        pass

    # 3) enclosure / enclosures
    try:
        enc = item.get('enclosure') or item.get('enclosures')
        if enc:
            if isinstance(enc, list):
                for e in enc:
                    if isinstance(e, dict):
                        url = e.get('url') or e.get('href')
                        if url:
                                    try:
                                        _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='enclosure')
                                    except Exception:
                                        pass
                                    return url, 'enclosure'
                    else:
                        # feedparser object
                        try:
                            url = getattr(e, 'href', None) or getattr(e, 'url', None)
                            if url:
                                return url, 'enclosure'
                        except Exception:
                            continue
            elif isinstance(enc, dict):
                url = enc.get('url') or enc.get('href')
                if url:
                    return url, 'enclosure'
    except Exception:
        pass

    # 4) og:image metadata from provided HTML content (preferred) or from fetching article url
    try:
        og_url = None
        # If caller didn't provide HTML, attempt a best-effort fetch of the article HTML
        if not content_html and allow_fetch:
            try:
                url_candidate = item.get('url') or item.get('link') or item.get('source_url')
                if url_candidate:
                    import requests
                    headers = {'User-Agent': 'VARADHIBackend/1.0 (+https://example.com)'}
                    try:
                        resp = requests.get(url_candidate, timeout=(5, 10), headers=headers)
                        if getattr(resp, 'status_code', 0) and 200 <= resp.status_code < 400:
                            content_html = resp.text
                    except Exception:
                        content_html = None
            except Exception:
                content_html = None
        if content_html:
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(content_html, 'html.parser')
                og = soup.find('meta', property='og:image') or soup.find('meta', attrs={'name': 'og:image'})
                if og and og.get('content'):
                    og_url = og.get('content')
                # also check link rel=image_src
                if not og_url:
                    l = soup.find('link', rel='image_src')
                    if l and l.get('href'):
                        og_url = l.get('href')
            except Exception:
                og_url = None
        if og_url:
            try:
                _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='og_image')
            except Exception:
                pass
            return og_url, 'og_image'
    except Exception:
        pass

    # 5) twitter:image meta
    try:
        tw_url = None
        if content_html:
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(content_html, 'html.parser')
                tw = soup.find('meta', attrs={'name': 'twitter:image'}) or soup.find('meta', attrs={'property': 'twitter:image'})
                if tw and tw.get('content'):
                    tw_url = tw.get('content')
            except Exception:
                tw_url = None
        if tw_url:
            try:
                _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='twitter_image')
            except Exception:
                pass
            return tw_url, 'twitter_image'
    except Exception:
        pass

    # 6) structured JSON-LD image
    try:
        ld_url = None
        if content_html:
            try:
                import json
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(content_html, 'html.parser')
                for s in soup.find_all('script', type='application/ld+json'):
                    try:
                        data = json.loads(s.string or '{}')
                        # JSON-LD may be dict or list
                        if isinstance(data, dict):
                            imgs = data.get('image') or data.get('thumbnailUrl')
                            if isinstance(imgs, list) and imgs:
                                ld_url = imgs[0]
                                break
                            if isinstance(imgs, str) and imgs:
                                ld_url = imgs
                                break
                    except Exception:
                        continue
            except Exception:
                ld_url = None
        if ld_url:
            try:
                _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='json_ld')
            except Exception:
                pass
            return ld_url, 'json_ld'
    except Exception:
        pass

    # 7) item.image (structured field)
    try:
        img = item.get('image') or (item.get('media') or {}).get('image') if isinstance(item.get('media'), dict) else None
        if img:
            if isinstance(img, dict):
                url = img.get('url') or img.get('src')
                if url:
                    try:
                        _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='item_image')
                    except Exception:
                        pass
                    return url, 'item_image'
            else:
                try:
                    url = getattr(img, 'href', None) or getattr(img, 'url', None) or getattr(img, 'src', None)
                    if url:
                        return url, 'item_image'
                except Exception:
                    pass
    except Exception:
        pass

    # 8) provider-specific selectors (search common article containers)
    try:
        if content_html:
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(content_html, 'html.parser')

                # Allow provider-specific selector sets to be applied when provider known
                try:
                    provider = resolve_provider(item.get('source_url') or item.get('link') or item.get('url'))
                except Exception:
                    provider = ''

                provider_selectors_map = {
                    'tv9telugu': ['.td-post-content .entry-thumb img', '.td-post-featured-image img', '.article img', 'figure img'],
                    'sakshi': ['.article-header img', '.story img', 'figure img'],
                    'ntvtelugu': ['.entry img', '.post img', 'figure img'],
                    'telanganatoday': ['.entry-content img', '.td-post-content img', 'figure img'],
                    'eenadu': ['.article img', '.story img', 'figure img'],
                }

                default_selectors = ['.article img', '.post img', '.story img', '.entry img', '.article-body img', 'figure img', '.td-post-content img']

                selectors = []
                if provider and provider in provider_selectors_map:
                    selectors.extend(provider_selectors_map.get(provider) or [])
                selectors.extend(default_selectors)

                for sel in selectors:
                    img = soup.select_one(sel)
                    if img and img.get('src'):
                        try:
                            _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='provider_selector', selector=sel, provider=provider)
                        except Exception:
                            pass
                        return img.get('src'), 'provider_selector'
            except Exception:
                pass
    except Exception:
        pass

    # 9) first <img> from content_html
    try:
        if content_html:
            first = extract_first_image(content_html)
            if first:
                try:
                    _maybe_structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='img_tag')
                except Exception:
                    pass
                return first, 'img_tag'
    except Exception:
        pass

    # 10) fallback: generate a predictable placeholder based on source domain
    try:
        url_candidate = item.get('url') or item.get('link') or item.get('source_url')
        if url_candidate:
            import hashlib as _hashlib
            h = _hashlib.sha1(url_candidate.encode('utf-8'), usedforsecurity=False).hexdigest()[:10]
            # Use picsum.photos seeded endpoint as a visual placeholder
            placeholder = f'https://picsum.photos/seed/{h}/800/450'
            try:
                from apps.core.utils.logging import structured_log
                structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='fallback')
            except Exception:
                pass
            return placeholder, 'fallback'
    except Exception:
        pass

    # 9) fallback: generate a predictable placeholder based on source domain
    try:
        url_candidate = item.get('url') or item.get('link') or item.get('source_url')
        if url_candidate:
            import hashlib as _hashlib
            h = _hashlib.sha1(url_candidate.encode('utf-8'), usedforsecurity=False).hexdigest()[:10]
            # Use picsum.photos seeded endpoint as a visual placeholder
            placeholder = f'https://picsum.photos/seed/{h}/800/450'
            try:
                from apps.core.utils.logging import structured_log
                structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source='fallback')
            except Exception:
                pass
            return placeholder, 'fallback'
    except Exception:
        pass

    return None, None

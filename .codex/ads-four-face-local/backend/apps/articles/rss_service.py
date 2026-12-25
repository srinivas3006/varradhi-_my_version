"""RSS ingestion service: fetch and normalize RSS entries using feedparser.

Produces normalized items compatible with the existing `_persist_normalized_items`
helper in `apps.articles.tasks`.
"""
from __future__ import annotations

import logging
from typing import List, Tuple

import feedparser
try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

from apps.core.utils.logging import structured_log
from apps.core.metrics import REGIONAL_ARTICLES_INGESTED, RSS_FETCH_FAILURES

logger = logging.getLogger(__name__)

# Safety caps
DEFAULT_MAX_FEEDS = 50
DEFAULT_MAX_ITEMS_PER_FEED = 100


def _parse_published(entry: dict):
    from apps.articles.normalization import parse_rss_published

    return parse_rss_published(entry)


def _normalize_feed_entry(entry: dict, source_name: str, language: str | None = None) -> dict:
    """Return a normalized dict that mirrors the structure used by other providers."""
    from apps.articles.normalization import normalize_feed_entry

    return normalize_feed_entry(entry, source_name=source_name, language=language)


def fetch_feed(url: str, source_name: str, language: str | None = None, timeout: tuple = (5, 20)) -> List[dict]:
    """Fetch a single RSS/Atom feed and return a list of normalized items.

    Uses `requests` with explicit timeouts to avoid blocking feedparser network calls.
    Returns an empty list on failure and increments metrics.
    """
    if not url:
        try:
            structured_log('error', 'rss_source_missing_url', source=source_name)
        except Exception:
            pass
        return []

    try:
        from apps.articles import http_client
        resp = http_client.get(url, timeout=timeout)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    except Exception as exc:
        try:
            RSS_FETCH_FAILURES.labels(source=source_name).inc()
        except Exception:
            pass
        logger.exception('RSS fetch/parse failed for %s: %s', source_name, exc)
        structured_log('error', 'rss_fetch_failed', source=source_name, url=url, error=str(exc))
        return []

    entries = getattr(parsed, 'entries', []) or []
    # If feedparser considers the feed malformed, try a resilient fallback using BeautifulSoup
    if (not entries) and getattr(parsed, 'bozo', False) and BeautifulSoup is not None:
        try:
            soup = BeautifulSoup(resp.content, 'xml')
            items = soup.find_all('item') or soup.find_all('entry')
            entries = []
            for it in items:
                try:
                    e = {}
                    t = it.find('title')
                    l = it.find('link')
                    d = it.find('description') or it.find('summary')
                    pub = it.find('pubDate') or it.find('published') or it.find('updated')
                    e['title'] = t.text if t else ''
                    # link tags in atom may be objects; try href attr
                    if l:
                        try:
                            e['link'] = l.get('href') or l.text
                        except Exception:
                            e['link'] = l.text if l else ''
                    else:
                        e['link'] = ''
                    e['summary'] = d.text if d else ''
                    e['published'] = pub.text if pub else None
                    entries.append(e)
                except Exception:
                    continue
        except Exception:
            # Fallback failed — keep parsed.entries as-is (possibly empty)
            entries = getattr(parsed, 'entries', []) or []

    normalized = []
    for e in entries:
        try:
            norm = _normalize_feed_entry(e, source_name=source_name, language=language)
            normalized.append(norm)
        except Exception:
            logger.exception('Failed normalizing entry from %s', source_name)
            continue

    try:
        structured_log('info', 'rss_feed_fetch_success', source=source_name, url=url, entries=len(normalized))
    except Exception:
        pass

    # Enforce a per-feed item cap to avoid unbounded ingestion from large feeds
    if isinstance(normalized, list) and len(normalized) > DEFAULT_MAX_ITEMS_PER_FEED:
        return normalized[:DEFAULT_MAX_ITEMS_PER_FEED]
    return normalized


def validate_rss_source(source: dict) -> dict | None:
    """Validate and normalize a source dict.

    Returns normalized dict with keys: name, urls (list), language, state, district_priority.
    Returns None if the source is invalid.
    """
    if not isinstance(source, dict):
        return None
    name = source.get('name')
    if not name:
        return None
    urls = []
    if source.get('urls') and isinstance(source.get('urls'), (list, tuple)):
        urls = [u for u in source.get('urls') if isinstance(u, str) and u.strip()]
    elif source.get('url') and isinstance(source.get('url'), str) and source.get('url').strip():
        urls = [source.get('url').strip()]

    if not urls:
        try:
            structured_log('warning', 'rss_source_missing_url', source=name)
        except Exception:
            pass
        return None

    return {
        'name': name,
        'urls': urls,
        'language': source.get('language'),
        'state': source.get('state'),
        'district_priority': source.get('district_priority', []),
    }


def fetch_all(feeds: list, max_feeds: int | None = None, max_items_per_feed: int | None = None, timeout: tuple = (5, 20)) -> Tuple[list, dict]:
    """Fetch and aggregate normalized entries from multiple feed definitions.

    Each feed in `feeds` should be dict with keys: name, urls|url, language, state.
    Returns a tuple `(items, stats)` where `items` is a list of normalized items and
    `stats` includes counters like `feeds_processed` and `items_seen`.
    This function will try multiple candidate URLs for each source and emit
    validation structured logs: `rss_source_valid` on success and `rss_source_failed` on persistent failure.
    """
    result = []
    stats = {'feeds_processed': 0, 'items_seen': 0}
    max_feeds = int(max_feeds or DEFAULT_MAX_FEEDS)
    max_items_per_feed = int(max_items_per_feed or DEFAULT_MAX_ITEMS_PER_FEED)

    for f in feeds:
        if stats['feeds_processed'] >= max_feeds:
            try:
                structured_log('warning', 'rss_feed_limit_reached', processed=stats['feeds_processed'], max_feeds=max_feeds)
            except Exception:
                logger.warning('rss_feed_limit_reached %s/%s', stats['feeds_processed'], max_feeds)
            break

        validated = validate_rss_source(f)
        if not validated:
            # source invalid or missing URLs
            try:
                structured_log('warning', 'rss_source_missing_url', source=(f.get('name') or 'unknown'))
            except Exception:
                pass
            try:
                RSS_FETCH_FAILURES.labels(source=(f.get('name') or 'unknown')).inc()
            except Exception:
                pass
            continue

        name = validated.get('name')
        urls = validated.get('urls') or []
        lang = validated.get('language')
        state = validated.get('state')

        source_success = False
        total_items_for_source = 0
        last_error = None
        for url in urls:
            try:
                try:
                    structured_log('info', 'rss_source_trying_candidate', source=name, url=url, state=state)
                except Exception:
                    pass

                items = fetch_feed(url, source_name=name, language=lang, timeout=timeout)
                if items:
                    # enforce per-feed cap
                    if max_items_per_feed and len(items) > max_items_per_feed:
                        items = items[:max_items_per_feed]
                    for it in items:
                        it['_source'] = name
                        it['_state'] = state
                        result.append(it)
                    total_items_for_source += len(items)
                    source_success = True
                    try:
                        structured_log('info', 'rss_source_valid', source=name, url=url, items=len(items), state=state)
                    except Exception:
                        pass
                    # Stop trying additional candidate URLs once one succeeded
                    break
                else:
                    # parsed but no entries; treat as non-fatal but continue trying other URLs
                    try:
                        structured_log('info', 'rss_source_no_entries', source=name, url=url, state=state)
                    except Exception:
                        pass
                    continue
            except Exception as exc:
                last_error = str(exc)
                try:
                    structured_log('warning', 'rss_source_try_failed', source=name, url=url, error=last_error)
                except Exception:
                    pass
                continue

        # record metrics and a final status
        try:
            REGIONAL_ARTICLES_INGESTED.labels(state=state or 'unknown', source=name).inc(total_items_for_source or 0)
        except Exception:
            pass

        if not source_success:
            try:
                RSS_FETCH_FAILURES.labels(source=name).inc()
            except Exception:
                pass
            try:
                structured_log('error', 'rss_source_failed', source=name, state=state, last_error=last_error)
            except Exception:
                pass

        stats['feeds_processed'] += 1
        stats['items_seen'] += total_items_for_source

    return result, stats

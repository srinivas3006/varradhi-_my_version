from __future__ import annotations

from datetime import datetime

from .validators import normalize_language, normalize_source_name, normalize_thumbnail_url, normalize_url, safe_str


def parse_rss_published(entry: dict):
    try:
        if 'published_parsed' in entry and entry.published_parsed:
            return datetime(*entry.published_parsed[:6])
        if 'updated_parsed' in entry and entry.updated_parsed:
            return datetime(*entry.updated_parsed[:6])
        published = entry.get('published') or entry.get('updated') or None
        if published:
            try:
                return datetime.fromisoformat(published)
            except Exception:
                return None
    except Exception:
        return None
    return None


def normalize_feed_entry(entry: dict, source_name: str, language: str | None = None) -> dict:
    """Return the legacy normalized RSS item consumed by task persistence."""
    entry = entry if isinstance(entry, dict) else {}
    title = safe_str(entry.get('title')) or 'Untitled'
    summary = entry.get('summary') or entry.get('description') or ''
    content = ''
    if entry.get('content') and isinstance(entry.get('content'), list):
        try:
            content = entry.get('content')[0].get('value', '')
        except Exception:
            content = ''
    link = normalize_url(entry.get('link') or entry.get('id') or '')
    published = parse_rss_published(entry) or None
    thumbnail = ''

    if 'media_thumbnail' in entry:
        try:
            thumbs = entry.media_thumbnail
            if isinstance(thumbs, list) and thumbs:
                thumbnail = thumbs[0].get('url', '')
        except Exception:
            pass
    if not thumbnail and 'media_content' in entry:
        try:
            media_content = entry.media_content
            if isinstance(media_content, list) and media_content:
                thumbnail = media_content[0].get('url', '')
        except Exception:
            pass

    return {
        'title': title,
        'summary': summary,
        'content': content or summary,
        'thumbnail_url': normalize_thumbnail_url(thumbnail),
        'source_url': link,
        'source_name': normalize_source_name(source_name),
        'language': normalize_language(language, default='te'),
        'published_at': published,
    }

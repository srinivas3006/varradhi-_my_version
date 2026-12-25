"""Helpers to detect breaking and featured news during ingestion.

These functions are intentionally conservative and parameterized via Django
settings where available. They operate on normalized article data plus
computed `priority_score`, `state`, `district` and `matched_keywords`.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from django.utils import timezone
from django.conf import settings

BREAKING_KEYWORDS_EN = [
    'breaking', 'fire', 'accident', 'election', 'alert', 'live', 'emergency', 'attack'
]
BREAKING_KEYWORDS_TE = [
    'బ్రేకింగ్', 'ప్ర‌మాదం', 'ప్ర‌మాదంలేదు', 'ప్రమాదం', 'అగ్ని', 'అలర్ట్', 'ఎమర్జెన్సీ'
]


def _text_contains_keywords(text: str, keywords: list) -> bool:
    if not text:
        return False
    txt = text.lower()
    for kw in keywords:
        if kw.lower() in txt:
            return True
    return False


def detect_breaking_news(article_data: dict, priority_score: float | None = None) -> bool:
    """Return True when the article should be considered breaking.

    article_data should contain: title, summary, content, published_at, state, district, is_regional
    """
    title = (article_data.get('title') or '')
    summary = (article_data.get('summary') or '')
    content = (article_data.get('content') or '')
    published = article_data.get('published_at')
    is_regional = bool(article_data.get('is_regional'))
    state = article_data.get('state')

    now = timezone.now()
    # Recency window (minutes)
    recency_minutes = int(getattr(settings, 'BREAKING_RECENCY_MINUTES', 30))

    # Priority threshold (score range 0-100)
    priority_threshold = float(getattr(settings, 'BREAKING_PRIORITY_THRESHOLD', 60.0))

    # Check recency
    try:
        if isinstance(published, datetime):
            age = (now - published).total_seconds() / 60.0
            recent = age <= recency_minutes
        else:
            recent = False
    except Exception:
        recent = False

    # Keyword matches (English + Telugu)
    text_blob = ' '.join([title, summary, content])
    has_breaking_kw = _text_contains_keywords(text_blob, BREAKING_KEYWORDS_EN) or _text_contains_keywords(text_blob, BREAKING_KEYWORDS_TE)

    # High priority also counts
    high_priority = False
    try:
        if priority_score is not None:
            high_priority = float(priority_score) >= priority_threshold
    except Exception:
        high_priority = False

    # Regional importance: prefer regional articles
    regional_boost = is_regional or (state is not None)

    # Decision rules: conservative OR combinations
    if has_breaking_kw and (recent or regional_boost or high_priority):
        return True
    if recent and (high_priority or regional_boost):
        return True

    return False


def detect_featured_news(article_data: dict, priority_score: float | None = None) -> bool:
    """Return True when the article should be marked featured.

    Uses configurable thresholds; featured implies editorial prominence.
    """
    title = (article_data.get('title') or '')
    published = article_data.get('published_at')
    district = article_data.get('district')
    is_regional = bool(article_data.get('is_regional'))
    is_breaking = bool(article_data.get('is_breaking'))

    now = timezone.now()
    # Featured threshold
    featured_priority = float(getattr(settings, 'FEATURED_PRIORITY_THRESHOLD', 80.0))
    featured_priority_lower = float(getattr(settings, 'FEATURED_PRIORITY_LOWER_THRESHOLD', 60.0))
    # Recent window for featured (hours)
    recent_hours = int(getattr(settings, 'FEATURED_RECENT_HOURS', 6))

    try:
        if isinstance(published, datetime):
            hours = (now - published).total_seconds() / 3600.0
            recent = hours <= recent_hours
        else:
            recent = False
    except Exception:
        recent = False

    try:
        priority_val = float(priority_score) if priority_score is not None else 0.0
    except Exception:
        priority_val = 0.0

    # Strong featured: very high priority and recent
    if priority_val >= featured_priority and recent:
        return True

    # Secondary rule: medium priority + regional + district present
    if priority_val >= featured_priority_lower and is_regional and district:
        return True

    # Breaking items often promoted
    if is_breaking and priority_val >= featured_priority_lower and recent:
        return True

    return False

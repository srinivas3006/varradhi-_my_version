from __future__ import annotations

from datetime import datetime
from typing import Any

from django.utils import timezone
from django.utils.dateparse import parse_datetime


def safe_str(value: Any, default: str = '', max_length: int | None = None) -> str:
    if value is None:
        text = default
    elif isinstance(value, str):
        text = value
    else:
        text = str(value)
    text = text.strip()
    if max_length is not None:
        text = text[:max_length]
    return text


def safe_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def normalize_language(value: Any, default: str = 'en') -> str:
    language = safe_str(value or default).lower()
    return language or default


def normalize_url(value: Any) -> str:
    return safe_str(value)


def normalize_source_name(value: Any, default: str = '') -> str:
    return safe_str(value or default, max_length=200)


def normalize_thumbnail_url(value: Any, max_length: int | None = None) -> str:
    thumbnail = safe_str(value)
    if max_length is not None:
        return thumbnail[:max_length]
    return thumbnail


def parse_provider_datetime(value: Any):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return parse_datetime(value)
        except Exception:
            return None
    return None


def ensure_aware_or_none(value):
    if not value:
        return None
    try:
        if timezone.is_naive(value):
            return timezone.make_aware(value, timezone.get_current_timezone())
    except Exception:
        return value
    return value

from __future__ import annotations

import re
from typing import Any, TypedDict

from django.utils.html import strip_tags

from .validators import normalize_thumbnail_url, safe_dict, safe_str


class NormalizedVideo(TypedDict, total=False):
    youtube_video_id: str
    title: str
    description: str
    thumbnail_url: str
    channel_name: str
    is_live: bool
    published_at: Any
    provider: str


def clean_video_text(text: str, max_length: int = 500) -> str:
    if not text:
        return ''
    try:
        import html as _html

        text = _html.unescape(text)
    except Exception:
        pass
    try:
        text = strip_tags(text)
    except Exception:
        pass
    parts = re.split(r"\r?\n\r?\n+", text)
    if parts:
        text = parts[0]
    text = re.sub(r'https?://\S+|www\.\S+', '', text)
    text = re.sub(r'#\S+', '', text)
    try:
        text = re.sub(r'[\U00010000-\U0010ffff]', '', text)
    except re.error:
        text = ''.join(ch for ch in text if ord(ch) < 0x10000)
    text = ' '.join(text.split())
    return text[:max_length]


def extract_youtube_video_id(item: dict) -> str:
    raw_id = item.get('id') if isinstance(item, dict) else None
    if isinstance(raw_id, dict):
        video_id = raw_id.get('videoId') or raw_id.get('id')
    else:
        video_id = raw_id
    return safe_str(video_id)


def calculate_live_sort_score(title: str, channel_name: str) -> int:
    score = 0
    lower_title = (title or '').lower()
    lower_channel = (channel_name or '').lower()
    if 'live' in lower_title:
        score += 5
    if 'breaking' in lower_title:
        score += 3
    if 'election' in lower_title:
        score += 2
    if 'politics' in lower_title:
        score += 2
    if 'news' in lower_channel:
        score += 2
    return score


def normalize_youtube_live_item(
    item: dict,
    *,
    title_max: int = 250,
    channel_max: int = 100,
    description_max: int = 500,
    thumbnail_max: int = 500,
) -> NormalizedVideo:
    item = item if isinstance(item, dict) else {}
    video_id = extract_youtube_video_id(item)
    snippet = safe_dict(item.get('snippet'))
    title = clean_video_text(snippet.get('title') or '', title_max)
    channel_name = clean_video_text(snippet.get('channelTitle') or '', channel_max) or 'Unknown'
    description = clean_video_text(snippet.get('description') or '', description_max)
    thumbnails = safe_dict(snippet.get('thumbnails'))
    thumb = safe_dict(thumbnails.get('high') or thumbnails.get('medium') or thumbnails.get('default'))
    thumbnail_url = safe_str(thumb.get('url'))
    if not thumbnail_url and video_id:
        thumbnail_url = f'https://img.youtube.com/vi/{video_id}/hqdefault.jpg'
    return {
        'youtube_video_id': video_id,
        'title': title,
        'description': description,
        'thumbnail_url': normalize_thumbnail_url(thumbnail_url, max_length=thumbnail_max),
        'channel_name': channel_name,
        'is_live': True,
        'published_at': snippet.get('publishedAt'),
        'provider': 'youtube',
        'sort_order': calculate_live_sort_score(title, channel_name),
        'youtube_url': f'https://www.youtube.com/watch?v={video_id}' if video_id else '',
    }

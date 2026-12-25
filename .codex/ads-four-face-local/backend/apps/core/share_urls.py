from __future__ import annotations

from django.conf import settings


def public_share_url(path: str) -> str:
    clean_path = '/' + str(path or '').lstrip('/')
    base_url = getattr(settings, 'PUBLIC_SHARE_BASE_URL', '').strip().rstrip('/')
    if not base_url:
        return clean_path
    return f'{base_url}{clean_path}'


def article_share_url(slug: str) -> str:
    return public_share_url(f'/article/{slug}/')


def poster_share_url(poster_id) -> str:
    return public_share_url(f'/poster/{poster_id}/')


def video_share_url(video_id) -> str:
    return public_share_url(f'/video/{video_id}/')


def poll_share_url(poll_id) -> str:
    return public_share_url(f'/poll/{poll_id}/')


def ugc_share_url(submission_id) -> str:
    return public_share_url(f'/ugc/{submission_id}/')

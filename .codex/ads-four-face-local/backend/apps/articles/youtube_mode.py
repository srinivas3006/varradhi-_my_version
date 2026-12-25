from __future__ import annotations

from django.conf import settings

VALID_YOUTUBE_FEED_MODES = {
    'client_only',
    'client_first',
    'trusted_channels',
    'disabled',
}


def youtube_feed_mode(settings_obj=None) -> str:
    settings_obj = settings_obj or settings
    raw_mode = (getattr(settings_obj, 'YOUTUBE_FEED_MODE', '') or '').strip().lower()
    if raw_mode in VALID_YOUTUBE_FEED_MODES:
        return raw_mode

    client_channel_id = (getattr(settings_obj, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
    if bool(getattr(settings_obj, 'ENABLE_CLIENT_YOUTUBE_ONLY', True) and client_channel_id):
        return 'client_only'
    return 'trusted_channels'


def youtube_ingestion_disabled(settings_obj=None) -> bool:
    return youtube_feed_mode(settings_obj) == 'disabled'


def youtube_client_only(settings_obj=None) -> bool:
    return youtube_feed_mode(settings_obj) == 'client_only'


def youtube_client_first(settings_obj=None) -> bool:
    return youtube_feed_mode(settings_obj) == 'client_first'


def youtube_trusted_channels(settings_obj=None) -> bool:
    return youtube_feed_mode(settings_obj) == 'trusted_channels'


def configured_youtube_channels(settings_obj, channels) -> list[dict]:
    mode = youtube_feed_mode(settings_obj)
    if mode == 'disabled':
        return []

    client_channel_id = (getattr(settings_obj, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
    client_channel_name = (getattr(settings_obj, 'CLIENT_YOUTUBE_CHANNEL_NAME', '') or '').strip()
    client_channel = None
    if client_channel_id:
        client_channel = {
            'channel_id': client_channel_id,
            'name': client_channel_name or 'Client YouTube Channel',
        }

    trusted = list(channels or [])
    if mode == 'client_only':
        return [client_channel] if client_channel else []

    if mode == 'client_first':
        ordered = []
        if client_channel:
            ordered.append(client_channel)
        ordered.extend(trusted)
        return _dedupe_channels(ordered)

    return _dedupe_channels(trusted)


def allows_dynamic_channel_resolution(settings_obj=None) -> bool:
    return youtube_feed_mode(settings_obj) == 'trusted_channels'


def allows_generic_search(settings_obj=None) -> bool:
    return youtube_feed_mode(settings_obj) == 'trusted_channels'


def _dedupe_channels(channels: list[dict]) -> list[dict]:
    seen = set()
    ordered: list[dict] = []
    for channel in channels:
        channel_id = str((channel or {}).get('channel_id') or '').strip()
        key = channel_id or str((channel or {}).get('name') or '').strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(channel)
    return ordered

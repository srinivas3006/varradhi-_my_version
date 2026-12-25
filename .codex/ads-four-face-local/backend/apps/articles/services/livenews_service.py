from __future__ import annotations

import logging
import os
import re
import time
import requests

from celery.exceptions import MaxRetriesExceededError
from django.conf import settings
from django.db import DatabaseError, IntegrityError
from django.utils import timezone
from django.utils.html import strip_tags
from requests.exceptions import RequestException

from apps.core.utils.logging import structured_log
from apps.articles.youtube_mode import configured_youtube_channels, youtube_feed_mode
from apps.articles.normalization import normalize_newsapi_item as _normalize_newsapi_item
from apps.articles.normalization import normalize_gnews_item as _normalize_gnews_item
from apps.articles.persistence.article_persistence import persist_articles as _persist_normalized_items

logger = logging.getLogger(__name__)

class LiveNewsService:
    def run(self, task_self):
        # Production-grade search-only live-news ingestion
        from apps.articles.models import LiveNews
        import os
        import time
        import re
        import requests
        from django.db import DatabaseError, IntegrityError
        from django.utils.html import strip_tags
        from apps.core.utils.logging import structured_log

        from apps.core.metrics import FETCH_LIVE_NEWS, EXTERNAL_API_SUCCESS, EXTERNAL_API_FAILURE

        # Config
        try:
            FETCH_LIVE_NEWS.inc()
        except Exception:
            pass
        MAX_ATTEMPTS = 3
        BACKOFF_BASE = 1.5
        MAX_RESULTS = 10  # keep between 5-10 for performance

        # Field limits (match model constraints)
        TITLE_MAX = 250
        CHANNEL_MAX = 100
        DESCRIPTION_MAX = 500
        THUMB_MAX = 500

        def clean_text(text: str, max_length: int = 500) -> str:
            """Clean text for DB storage.

            - strip HTML
            - remove URLs
            - remove hashtags
            - collapse whitespace
            - strip emojis
            - keep only first paragraph
            - truncate to max_length
            """
            if not text:
                return ''
            try:
                import html as _html
                # unescape HTML entities
                text = _html.unescape(text)
            except Exception:
                pass

            # strip HTML tags
            try:
                text = strip_tags(text)
            except Exception:
                pass

            # keep only first paragraph (up to first double newline)
            parts = re.split(r"\r?\n\r?\n+", text)
            if parts:
                text = parts[0]

            # remove URLs
            text = re.sub(r'https?://\S+|www\.\S+', '', text)

            # remove hashtags (#word)
            text = re.sub(r'#\S+', '', text)

            # remove emojis (astral plane)
            try:
                text = re.sub(r'[\U00010000-\U0010ffff]', '', text)
            except re.error:
                text = ''.join(ch for ch in text if ord(ch) < 0x10000)

            # collapse whitespace
            text = ' '.join(text.split())

            # final truncate
            return text[:max_length]

        def calculate_score(title: str, channel_name: str) -> int:
            """Calculate sort score for ranking."""
            score = 0
            lt = (title or '').lower()
            lc = (channel_name or '').lower()
            if 'live' in lt:
                score += 5
            if 'breaking' in lt:
                score += 3
            if 'election' in lt:
                score += 2
            if 'politics' in lt:
                score += 2
            if 'news' in lc:
                score += 2
            if client_first_active and client_channel_name and lc == client_channel_name.lower():
                score -= 1000
            return score

        fetched = 0
        created = 0
        updated = 0
        skipped = 0

        try:
            try:
                from django.conf import settings as _settings
                api_key = getattr(_settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY')
                client_channel_id = (getattr(_settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
                client_channel_name = (getattr(_settings, 'CLIENT_YOUTUBE_CHANNEL_NAME', '') or '').strip()
                mode = youtube_feed_mode(_settings)
                client_only_active = mode == 'client_only'
                client_first_active = mode == 'client_first'
                trusted_channels_active = mode == 'trusted_channels'
            except Exception:
                api_key = os.environ.get('YOUTUBE_API_KEY')
                client_channel_id = ''
                client_channel_name = ''
                client_only_active = False
                client_first_active = False
                trusted_channels_active = True
                mode = 'trusted_channels'

            if mode == 'disabled':
                structured_log('info', 'fetch_live_news_disabled')
                return {'status': 'disabled', 'fetched': 0, 'created': 0, 'updated': 0, 'skipped': 0}

            items = []
            provider = None

            # Try channel-specific polling first (high-precision for Telugu channels)
            try:
                from apps.articles.youtube_sources import YOUTUBE_CHANNELS
                from apps.core.metrics import YOUTUBE_LIVE_INGESTED
                YOUTUBE_CHANNELS = configured_youtube_channels(_settings, YOUTUBE_CHANNELS)
                channel_items = []
                cooldown_failures = []
                other_failures = []
                empty_channels = []
                successful_channels = []
                total_channel_count = 0

                # Prefer using service helpers when available so tests can monkeypatch them.
                try:
                    if api_key:
                        from apps.articles.providers.youtube import search_live_video_for_channel as _svc_search
                        def search_live_video_for_channel(channel_id: str, api_key: str) -> dict:
                            try:
                                result = _svc_search(channel_id, api_key)
                                if result.get('rate_limited') or result.get('status') == 'cooldown':
                                    return {'item': None, 'error': 'cooldown', 'status': result.get('status_code'), 'body': result.get('error') or ''}
                                items = result.get('items') or []
                                if items:
                                    return {'item': items[0]}
                                if result.get('status') not in {'success', 'skipped'}:
                                    return {'item': None, 'error': 'other', 'exc': result.get('error')}
                                return {'item': None}
                            except Exception as exc:
                                text = str(exc).lower()
                                if 'quota' in text or '403' in text or '429' in text:
                                    return {'item': None, 'error': 'cooldown', 'exc': str(exc)}
                                return {'item': None, 'error': 'other', 'exc': str(exc)}
                    else:
                        raise ImportError('api key unavailable for service helper')
                except Exception:
                    def search_live_video_for_channel(channel_id: str, api_key: str) -> dict:
                        """Return dict with either 'item' or 'error'.

                        Uses YouTube Search API with eventType=live and maxResults=1.
                        Error 'cooldown' indicates quota/cooldown responses (403/429 or quota message).
                        """
                        from apps.articles.providers.youtube import search_live_video_for_channel as provider_search_live_video

                        result = provider_search_live_video(channel_id, api_key)
                        if result.get('rate_limited') or result.get('status') == 'cooldown':
                            return {
                                'item': None,
                                'error': 'cooldown',
                                'status': result.get('status_code'),
                                'body': result.get('error') or '',
                            }
                        items = result.get('items') or []
                        if items:
                            return {'item': items[0]}
                        if result.get('status') not in {'success', 'skipped'}:
                            return {'item': None, 'error': 'other', 'exc': result.get('error')}
                        return {'item': None}

                for ch in (YOUTUBE_CHANNELS or []):
                    try:
                        cid = ch.get('channel_id')
                        total_channel_count += 1
                        if mode == 'client_only' and str(cid or '').strip() != client_channel_id:
                            structured_log('warning', 'youtube_channel_blocked_client_only', channel=ch.get('name'), channel_id=cid)
                            continue
                        # If explicit channel_id not provided, try to resolve using search (best-effort)
                        if not cid:
                            if mode in {'client_only', 'client_first'}:
                                structured_log('warning', 'youtube_channel_skipped_no_client_id', channel=ch.get('name'))
                                continue
                            # use search.list to find channel by handle/name
                            try:
                                # Try to extract a reasonable query from channel_url or name
                                query = ch.get('channel_url') or ch.get('name')
                                # find channel id via search
                                from apps.articles.providers.youtube import resolve_channel_id

                                result = resolve_channel_id(query, api_key)
                                items = result.get('items') or []
                                if items:
                                    cid = items[0].get('snippet', {}).get('channelId') or items[0].get('id', {}).get('channelId')
                                    try:
                                        structured_log('info', 'youtube_channel_valid', channel=ch.get('name'), resolved_channel_id=cid)
                                    except Exception:
                                        pass
                            except Exception as exc:
                                structured_log('warning', 'youtube_channel_resolve_failed', channel=ch.get('name'), error=str(exc))
                                cid = None

                        if not cid:
                            # cannot resolve channel id - skip this source
                            structured_log('warning', 'youtube_channel_skipped_no_id', channel=ch.get('name'))
                            continue

                        res = search_live_video_for_channel(cid, api_key)
                        if isinstance(res, dict):
                            itm = res.get('item') if 'item' in res else res
                            if itm:
                                channel_items.append(itm)
                                successful_channels.append(ch.get('name'))
                                try:
                                    YOUTUBE_LIVE_INGESTED.labels(channel=ch.get('name')).inc()
                                except Exception:
                                    pass
                            else:
                                if res.get('error') == 'cooldown':
                                    cooldown_failures.append(ch.get('name'))
                                elif res.get('error'):
                                    other_failures.append(ch.get('name'))
                                else:
                                    empty_channels.append(ch.get('name'))
                    except Exception as exc:
                        structured_log('warning', 'youtube_channel_poll_failed', channel=ch.get('name'), error=str(exc))
                        continue

                # Preserve successful channel-specific polling results. Do not let
                # later generic searches overwrite these high-precision results.
                # If we have any successful live items, use them
                if channel_items:
                    items = channel_items
                    provider = 'channel_poll'
                else:
                    # If all channels failed due to cooldown and there were no other failures,
                    # enter cooldown-preserved mode: keep existing active LiveNews rows intact
                    if total_channel_count > 0 and len(cooldown_failures) == total_channel_count and not other_failures:
                        try:
                            structured_log('info', 'LIVE_NEWS_COOLDOWN_MODE', channels=cooldown_failures)
                        except Exception:
                            pass
                        try:
                            active_count = LiveNews.objects.filter(is_active=True).count()
                        except Exception:
                            active_count = 0
                        try:
                            structured_log('info', 'LIVE_NEWS_ACTIVE_PRESERVED', active_count=active_count)
                        except Exception:
                            pass
                        return {'status': 'cooldown_preserved', 'active_count': active_count, 'cooldown_channels': cooldown_failures}
            except Exception:
                # best-effort: if helper modules missing, continue to generic search
                pass

            if mode in {'client_only', 'client_first'} and not items:
                structured_log('info', 'fetch_live_news_no_items', provider='client_channel')
                stale_deleted = 0
                if 'empty_channels' in locals() and empty_channels and not cooldown_failures and not other_failures:
                    try:
                        from apps.articles.persistence.livenews_persistence import delete_stale_livenews

                        stale_deleted = delete_stale_livenews()
                    except Exception as exc:
                        structured_log('warning', 'live_news_stale_delete_failed', error=str(exc))
                return {'status': 'no_items', 'fetched': 0, 'created': 0, 'updated': 0, 'skipped': 0, 'provider': 'client_channel', 'stale_deleted': stale_deleted}

            if not api_key:
                environment = str(getattr(settings, 'ENVIRONMENT', '') or '').lower()
                production_like = environment in {'production', 'prod', 'staging'} and not bool(getattr(settings, 'DEBUG', False))
                if production_like:
                    structured_log('warning', 'fetch_live_news_no_api_key')
                    return {'status': 'skipped', 'fetched': 0, 'created': 0, 'updated': 0, 'skipped': 0}
                try:
                    from apps.articles.youtube_sources import YOUTUBE_CHANNELS as _configured_channels
                    has_configured_channels = bool(_configured_channels)
                except Exception:
                    has_configured_channels = False
                if not has_configured_channels and not items:
                    structured_log('warning', 'fetch_live_news_no_api_key')
                    return {'status': 'skipped', 'fetched': 0, 'created': 0, 'updated': 0, 'skipped': 0}
                api_key = ''

            def call_search(params: dict) -> list | None:
                from apps.articles.providers.youtube import search_youtube

                result = search_youtube(
                    params,
                    max_attempts=MAX_ATTEMPTS,
                    backoff_base=BACKOFF_BASE,
                    sleep=time.sleep,
                    structured_log=structured_log,
                )
                if result.get('status') != 'success':
                    return None
                return result.get('items') or []

            # Primary: live events (only run if channel_poll did not return items)
            if not items:
                if mode != 'trusted_channels':
                    structured_log('info', 'fetch_live_news_generic_blocked_client_only')
                    return {'status': 'no_items', 'fetched': 0, 'created': 0, 'updated': 0, 'skipped': 0, 'provider': 'client_channel'}
                query = 'breaking news india OR live news india OR politics news india'
                params_live = {
                    'part': 'snippet',
                    'eventType': 'live',
                    'type': 'video',
                    'q': query,
                    'maxResults': MAX_RESULTS,
                    'order': 'date',
                    'key': api_key,
                }

                items = call_search(params_live)
                provider = 'generic_live'

            # Emit provider used as structured production log
            try:
                structured_log('info', 'LIVE_NEWS_PROVIDER_USED', provider=provider)
            except Exception:
                pass

            if not items:
                structured_log('info', 'fetch_live_news_no_items', provider=provider)
                stale_deleted = 0
                if 'empty_channels' in locals() and empty_channels and not cooldown_failures and not other_failures:
                    try:
                        from apps.articles.persistence.livenews_persistence import delete_stale_livenews

                        stale_deleted = delete_stale_livenews()
                    except Exception as exc:
                        structured_log('warning', 'live_news_stale_delete_failed', error=str(exc))
                return {'status': 'no_items', 'fetched': 0, 'created': 0, 'updated': 0, 'skipped': 0, 'stale_deleted': stale_deleted}

            fetched = len(items)
            try:
                EXTERNAL_API_SUCCESS.labels(integration='youtube').inc()
            except Exception:
                pass

            # Enforce configured-source filtering: only keep results from
            # channels listed in YOUTUBE_CHANNELS (by channel_id).
            try:
                from apps.articles.youtube_sources import YOUTUBE_CHANNELS as _YTSRC
                allowed_channel_ids = set([str(ch.get('channel_id')).strip() for ch in (_YTSRC or []) if ch.get('channel_id')])
            except Exception:
                allowed_channel_ids = set()

            if allowed_channel_ids and provider != 'channel_poll':
                filtered = []
                rejected = 0
                for it in (items or []):
                    try:
                        snippet = (it.get('snippet') or {}) if isinstance(it, dict) else {}
                        ch_id = (snippet.get('channelId') or '')
                        if ch_id and str(ch_id) in allowed_channel_ids:
                            filtered.append(it)
                        else:
                            rejected += 1
                    except Exception:
                        rejected += 1
                try:
                    structured_log('info', 'LIVE_NEWS_FILTERED_CHANNEL', kept=len(filtered), rejected=rejected)
                except Exception:
                    pass
                items = filtered

            from apps.articles.persistence.livenews_persistence import persist_livenews_items

            return persist_livenews_items(
                items,
                fetched=fetched,
                skipped=skipped,
                title_max=TITLE_MAX,
                channel_max=CHANNEL_MAX,
                description_max=DESCRIPTION_MAX,
                thumbnail_max=THUMB_MAX,
                calculate_score=calculate_score,
            )
        except Exception as exc:
            structured_log('error', 'fetch_live_news_unexpected', error=str(exc))
            return {'status': 'skipped', 'fetched': fetched, 'created': created, 'updated': updated, 'skipped': skipped}


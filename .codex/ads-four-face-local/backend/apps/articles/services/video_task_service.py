from __future__ import annotations

import logging
import re
import requests

logger = logging.getLogger(__name__)
from apps.articles.youtube_mode import configured_youtube_channels as _mode_configured_youtube_channels, youtube_feed_mode


def _parse_iso_duration_to_seconds(duration_str: str) -> int:
    """Parse ISO8601 duration to seconds. Use `isodate` when available, fallback to regex."""
    if not duration_str:
        return 0
    try:
        import isodate
        duration = isodate.parse_duration(duration_str)
        try:
            return int(duration.total_seconds())
        except Exception:
            return int(getattr(duration, 'seconds', 0) or 0)
    except Exception:
        try:
            hours = int(re.search(r'(\d+)H', duration_str).group(1)) if re.search(r'(\d+)H', duration_str) else 0
            minutes = int(re.search(r'(\d+)M', duration_str).group(1)) if re.search(r'(\d+)M', duration_str) else 0
            seconds = int(re.search(r'(\d+)S', duration_str).group(1)) if re.search(r'(\d+)S', duration_str) else 0
            return hours * 3600 + minutes * 60 + seconds
        except Exception:
            return 0


def _is_vertical_thumbnail(url: str) -> bool:
    """Best-effort: download thumbnail and check aspect ratio (height > width)."""
    if not url:
        return False
    try:
        import io
        from PIL import Image
        from apps.articles import http_client
        resp = http_client.get(url, timeout=5)
        resp.raise_for_status()
        data = resp.content
        img = Image.open(io.BytesIO(data))
        w, h = img.size
        return h > w * 1.2
    except Exception:
        return False


def _configured_youtube_channels(settings_obj, channels):
    return _mode_configured_youtube_channels(settings_obj, channels)


def _client_channel_boost(settings_obj, channel_name: str) -> int:
    mode = youtube_feed_mode(settings_obj)
    if mode != 'client_first':
        return 0
    client_channel_name = (getattr(settings_obj, 'CLIENT_YOUTUBE_CHANNEL_NAME', '') or '').strip().lower()
    if not client_channel_name:
        return 0
    return 100000 if (channel_name or '').strip().lower() == client_channel_name else 0


def _youtube_video_fetch_limit(settings_obj) -> int:
    try:
        return max(1, int(getattr(settings_obj, 'YOUTUBE_VIDEO_FETCH_LIMIT', 50) or 50))
    except (TypeError, ValueError):
        return 50


class VideoTaskService:
    def run_youtube_shorts(self, task_self):
        """Fetch short-form videos from trusted Telugu channels by fetching latest uploads
        then enriching via `videos.list` to read `contentDetails.duration` and detect shorts."""
        import os
        from apps.articles.http_client import get as http_get
        from datetime import datetime, timedelta
        from django.conf import settings as _settings
        from apps.articles.youtube_sources import YOUTUBE_CHANNELS
        from apps.articles.models import NewsVideo
        from apps.core.utils.logging import structured_log
        from django.db import IntegrityError

        mode = youtube_feed_mode(_settings)
        if mode == 'disabled':
            structured_log('info', 'fetch_youtube_shorts_disabled')
            return {'status': 'disabled', 'created': 0, 'updated': 0}

        api_key = getattr(_settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY')
        if not api_key:
            structured_log('warning', 'fetch_youtube_shorts_no_api_key')
            return {'status': 'skipped', 'created': 0}

        created = 0
        updated = 0
        try:
            # search the last 7 days for shorts
            since = (datetime.utcnow() - timedelta(days=7)).isoformat() + 'Z'
            fetch_limit = _youtube_video_fetch_limit(_settings)
            fetched_items = 0
            for ch in _configured_youtube_channels(_settings, YOUTUBE_CHANNELS):
                if fetched_items >= fetch_limit:
                    break
                cid = ch.get('channel_id')
                if not cid:
                    continue
                remaining = fetch_limit - fetched_items
                params = {
                    'part': 'snippet',
                    'channelId': cid,
                    'type': 'video',
                    'publishedAfter': since,
                    'order': 'date',
                    'maxResults': min(25, remaining),
                    'key': api_key,
                }
                try:
                    resp = http_get('https://www.googleapis.com/youtube/v3/search', params=params, timeout=10, youtube_scope='shorts')
                    resp.raise_for_status()
                    items = (resp.json().get('items') or [])[:remaining]
                    fetched_items += len(items)
                except Exception as exc:
                    structured_log('warning', 'fetch_youtube_shorts_search_failed', channel=ch.get('name'), error=str(exc))
                    continue

                vids = []
                video_map = {}
                for it in items:
                    raw_id = it.get('id') or {}
                    vid = raw_id.get('videoId') if isinstance(raw_id, dict) else raw_id
                    if not vid:
                        continue
                    vid = str(vid)
                    snippet = it.get('snippet') or {}
                    title = snippet.get('title') or ''
                    desc = snippet.get('description') or ''
                    thumb = (snippet.get('thumbnails') or {}).get('high', {}).get('url') or ''
                    pub = snippet.get('publishedAt')
                    channel_name = snippet.get('channelTitle') or ch.get('name')
                    boost = _client_channel_boost(_settings, channel_name)
                    youtube_url = f'https://www.youtube.com/watch?v={vid}'
                    video_map[vid] = {
                        'title': title[:400], 'description': desc[:2000], 'thumbnail_url': thumb[:500], 'published_at': pub, 'channel_name': channel_name, 'youtube_url': youtube_url
                    }
                    vids.append(vid)

                if not vids:
                    continue

                # enrich with videos.list to get duration/stats
                try:
                    stats_url = 'https://www.googleapis.com/youtube/v3/videos'
                    sparams = {'part': 'statistics,contentDetails,liveStreamingDetails', 'id': ','.join(vids), 'key': api_key}
                    sresp = http_get(stats_url, params=sparams, timeout=10, youtube_scope='shorts_details')
                    sresp.raise_for_status()
                    sitems = sresp.json().get('items') or []
                    for s in sitems:
                        sid = s.get('id')
                        stats = s.get('statistics') or {}
                        content_det = s.get('contentDetails') or {}
                        live_det = s.get('liveStreamingDetails') or {}
                        views = int(stats.get('viewCount') or 0)
                        likes = int(stats.get('likeCount') or 0)
                        concurrent = int(live_det.get('concurrentViewers') or 0)
                        dur_seconds = _parse_iso_duration_to_seconds(content_det.get('duration'))
                        if sid in video_map:
                            # propagate liveStreamingDetails presence for downstream resolution
                            video_map[sid].update({'views_count': views, 'likes_count': likes, 'concurrent_viewers': concurrent, 'duration_seconds': dur_seconds, 'liveStreamingDetails_present': bool(live_det)})
                except Exception:
                    structured_log('warning', 'youtube_videos_list_failed_for_shorts', channel=ch.get('name'))

                # Post-process detection: duration OR title/description keywords OR vertical thumbnail
                for vid in list(video_map.keys()):
                    data = video_map.get(vid) or {}
                    try:
                        title = (data.get('title') or '').lower()
                        desc = (data.get('description') or '').lower()
                        dur = int(data.get('duration_seconds') or 0)
                        keyword_flag = ('#shorts' in title) or ('#shorts' in desc) or ('shorts' in title) or ('shorts' in desc)
                        vertical = False
                        try:
                            vertical = _is_vertical_thumbnail(data.get('thumbnail_url'))
                        except Exception:
                            vertical = False

                        is_short_flag = (dur <= 60 and dur > 0) or bool(keyword_flag) or bool(vertical)
                        data['is_short'] = bool(is_short_flag)
                        if is_short_flag:
                            structured_log('info', 'shorts_detected', video_id=vid, duration_seconds=dur, title=data.get('title'), vertical=vertical)
                        video_map[vid] = data
                    except Exception:
                        continue

                existing = NewsVideo.objects.filter(youtube_video_id__in=vids)
                existing_map = {str(o.youtube_video_id): o for o in existing}

                to_create = []
                to_update = []
                for vid in vids:
                    data = video_map.get(vid)
                    if not data:
                        continue
                    if not data.get('is_short'):
                        # safety: only persist if duration indicates short
                        continue
                    try:
                        from apps.articles.services import resolve_youtube_live_status
                        if vid in existing_map:
                            obj = existing_map[vid]
                            changed = False
                            # resolve live status and preserve True if already set
                            resolved = resolve_youtube_live_status(title=data.get('title') or '', concurrent_viewers=int(data.get('concurrent_viewers') or 0))
                            if resolved.get('is_live') and not getattr(obj, 'is_live', False):
                                obj.is_live = True
                                changed = True
                            if obj.title != data.get('title'):
                                obj.title = data.get('title')
                                changed = True
                            new_thumb = data.get('thumbnail_url')
                            if new_thumb:
                                if obj.thumbnail_url != new_thumb:
                                    obj.thumbnail_url = new_thumb
                                    changed = True
                            if obj.description != data.get('description'):
                                obj.description = data.get('description')
                                changed = True
                            if getattr(obj, 'duration_seconds', 0) != int(data.get('duration_seconds') or 0):
                                obj.duration_seconds = int(data.get('duration_seconds') or 0)
                                changed = True
                            if getattr(obj, 'is_short', False) != True:
                                obj.is_short = True
                                changed = True
                            obj.views_count = int(data.get('views_count') or 0)
                            obj.likes_count = int(data.get('likes_count') or 0)
                            obj.concurrent_viewers = int(data.get('concurrent_viewers') or 0)
                            priority_target = max(obj.video_priority or 0, 450 + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name')))
                            if obj.video_priority != priority_target:
                                obj.video_priority = priority_target
                                changed = True
                            if changed:
                                to_update.append(obj)
                        else:
                            # determine live status for new record
                            resolved = resolve_youtube_live_status(title=data.get('title') or '', concurrent_viewers=int(data.get('concurrent_viewers') or 0))
                            base_priority = 450 + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name'))
                            if resolved.get('is_live'):
                                base_priority = base_priority + 5000
                            inst = NewsVideo(
                                title=data.get('title'),
                                youtube_video_id=vid,
                                youtube_url=data.get('youtube_url'),
                                thumbnail_url=data.get('thumbnail_url'),
                                description=data.get('description'),
                                channel_name=data.get('channel_name'),
                                published_at=data.get('published_at'),
                                is_live=bool(resolved.get('is_live')),
                                is_trending=False,
                                is_breaking=False,
                                is_short=True,
                                duration_seconds=int(data.get('duration_seconds') or 0),
                                views_count=int(data.get('views_count') or 0),
                                likes_count=int(data.get('likes_count') or 0),
                                concurrent_viewers=int(data.get('concurrent_viewers') or 0),
                                video_priority=base_priority,
                                language='te',
                            )
                            to_create.append(inst)
                    except Exception as exc:
                        structured_log('warning', 'shorts_item_process_failed', video_id=vid, error=str(exc))

                # persist
                try:
                    if to_create:
                        NewsVideo.objects.bulk_create(to_create, batch_size=100)
                        created += len(to_create)
                    if to_update:
                        NewsVideo.objects.bulk_update(to_update, ['title', 'description', 'thumbnail_url', 'duration_seconds', 'is_short', 'views_count', 'likes_count', 'concurrent_viewers', 'video_priority', 'is_live'], batch_size=100)
                        updated += len(to_update)
                    if created or updated:
                        structured_log('info', 'shorts_saved', channel=ch.get('name'), created=created, updated=updated)
                except IntegrityError:
                    for inst in to_create:
                        try:
                            inst.save()
                            created += 1
                        except IntegrityError:
                            continue

            return {'status': 'success', 'created': created, 'updated': updated}

        except Exception as exc:
            structured_log('error', 'fetch_youtube_shorts_failed', error=str(exc))
            return {'status': 'failed', 'error': str(exc)}

    def run_latest_news_videos(self, task_self):
        """Fetch latest uploaded videos from trusted Telugu channels (last 24 hours)."""
        import os
        import time
        import requests
        from datetime import datetime, timedelta
        from django.conf import settings as _settings
        from apps.articles.youtube_sources import YOUTUBE_CHANNELS
        from apps.articles.models import NewsVideo
        from apps.core.utils.logging import structured_log
        from django.db import IntegrityError

        mode = youtube_feed_mode(_settings)
        if mode == 'disabled':
            structured_log('info', 'fetch_latest_news_videos_disabled')
            return {'status': 'disabled', 'created': 0, 'updated': 0}

        api_key = getattr(_settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY')
        if not api_key:
            structured_log('warning', 'fetch_latest_news_videos_no_api_key')
            return {'status': 'skipped', 'created': 0}

        now = datetime.utcnow()
        published_after = (now - timedelta(hours=24)).isoformat() + 'Z'

        created = 0
        updated = 0
        try:
            fetch_limit = _youtube_video_fetch_limit(_settings)
            fetched_items = 0
            for ch in _configured_youtube_channels(_settings, YOUTUBE_CHANNELS):
                if fetched_items >= fetch_limit:
                    break
                cid = ch.get('channel_id')
                if not cid:
                    structured_log('warning', 'youtube_channel_missing_id', channel=ch.get('name'))
                    continue
                remaining = fetch_limit - fetched_items
                params = {
                    'part': 'snippet',
                    'channelId': cid,
                    'order': 'date',
                    'type': 'video',
                    'publishedAfter': published_after,
                    'maxResults': min(20, remaining),
                    'key': api_key,
                }
                try:
                    from apps.articles.http_client import get as http_get
                    resp = http_get('https://www.googleapis.com/youtube/v3/search', params=params, timeout=10, youtube_scope='latest_videos')
                    resp.raise_for_status()
                    items = (resp.json().get('items') or [])[:remaining]
                    fetched_items += len(items)
                except Exception as exc:
                    structured_log('warning', 'fetch_latest_videos_failed', channel=ch.get('name'), error=str(exc))
                    continue

                # upsert into NewsVideo
                vids = []
                video_map = {}
                for it in items:
                    vid = None
                    raw_id = it.get('id') or {}
                    if isinstance(raw_id, dict):
                        vid = raw_id.get('videoId')
                    else:
                        vid = raw_id
                    if not vid:
                        continue
                    vid = str(vid)
                    snippet = it.get('snippet') or {}
                    title = snippet.get('title') or ''
                    desc = snippet.get('description') or ''
                    thumb = (snippet.get('thumbnails') or {}).get('high', {}).get('url') or ''
                    pub = snippet.get('publishedAt')
                    channel_name = snippet.get('channelTitle') or ch.get('name')
                    boost = _client_channel_boost(_settings, channel_name)
                    youtube_url = f'https://www.youtube.com/watch?v={vid}'
                    video_map[vid] = {
                        'title': title[:400], 'description': desc[:2000], 'thumbnail_url': thumb[:500], 'published_at': pub, 'channel_name': channel_name, 'youtube_url': youtube_url
                    }
                    vids.append(vid)

                # Enrich with statistics and duration via videos.list
                try:
                    if vids and api_key:
                        stats_url = 'https://www.googleapis.com/youtube/v3/videos'
                        sparams = {'part': 'statistics,liveStreamingDetails,contentDetails', 'id': ','.join(vids), 'key': api_key}
                        from apps.articles.http_client import get as http_get
                        sresp = http_get(stats_url, params=sparams, timeout=10, youtube_scope='latest_videos_details')
                        sresp.raise_for_status()
                        sitems = sresp.json().get('items') or []
                        for s in sitems:
                            sid = s.get('id')
                            stats = s.get('statistics') or {}
                            live_det = s.get('liveStreamingDetails') or {}
                            content_det = s.get('contentDetails') or {}
                            views = int(stats.get('viewCount') or 0)
                            likes = int(stats.get('likeCount') or 0)
                            concurrent = int(live_det.get('concurrentViewers') or 0)
                            duration_iso = content_det.get('duration')
                            dur_seconds = _parse_iso_duration_to_seconds(duration_iso)
                            if sid in video_map:
                                video_map[sid].update({'views_count': views, 'likes_count': likes, 'concurrent_viewers': concurrent, 'duration_seconds': dur_seconds, 'is_short': (dur_seconds <= 60)})
                except Exception:
                    structured_log('warning', 'youtube_videos_list_failed', channel=ch.get('name'))

                existing = NewsVideo.objects.filter(youtube_video_id__in=vids)
                existing_map = {str(o.youtube_video_id): o for o in existing}

                to_create = []
                to_update = []
                for vid in vids:
                    data = video_map.get(vid)
                    if not data:
                        continue
                    if vid in existing_map:
                        obj = existing_map[vid]
                        changed = False
                        # resolve live status and preserve existing True
                        from apps.articles.services import resolve_youtube_live_status
                        resolved = resolve_youtube_live_status(title=data.get('title') or '', concurrent_viewers=int(data.get('concurrent_viewers') or 0), search_item=None)
                        if resolved.get('is_live') and not getattr(obj, 'is_live', False):
                            obj.is_live = True
                            changed = True
                        if obj.title != data.get('title'):
                            obj.title = data.get('title')
                            changed = True
                        new_thumb = data.get('thumbnail_url')
                        if new_thumb:
                            if obj.thumbnail_url != new_thumb:
                                obj.thumbnail_url = new_thumb
                                changed = True
                        if obj.description != data.get('description'):
                            obj.description = data.get('description')
                            changed = True
                        # update stats + duration/is_short
                        if getattr(obj, 'views_count', 0) != int(data.get('views_count') or 0):
                            obj.views_count = int(data.get('views_count') or 0)
                            changed = True
                        if getattr(obj, 'likes_count', 0) != int(data.get('likes_count') or 0):
                            obj.likes_count = int(data.get('likes_count') or 0)
                            changed = True
                        if getattr(obj, 'concurrent_viewers', 0) != int(data.get('concurrent_viewers') or 0):
                            obj.concurrent_viewers = int(data.get('concurrent_viewers') or 0)
                            changed = True
                        if getattr(obj, 'duration_seconds', 0) != int(data.get('duration_seconds') or 0):
                            obj.duration_seconds = int(data.get('duration_seconds') or 0)
                            changed = True
                        if getattr(obj, 'is_short', False) != bool(data.get('is_short')):
                            obj.is_short = bool(data.get('is_short'))
                            changed = True
                        priority_target = max(obj.video_priority, 500 + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name')))
                        if obj.video_priority != priority_target:
                            obj.video_priority = priority_target
                            changed = True
                        if changed:
                            to_update.append(obj)
                    else:
                        # determine live status for new record
                        from apps.articles.services import resolve_youtube_live_status
                        resolved = resolve_youtube_live_status(title=data.get('title') or '', concurrent_viewers=int(data.get('concurrent_viewers') or 0), search_item=None)
                        base_priority = 500 + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name'))
                        if resolved.get('is_live'):
                            base_priority = base_priority + 5000
                        inst = NewsVideo(
                            title=data.get('title'),
                            youtube_video_id=vid,
                            youtube_url=data.get('youtube_url'),
                            thumbnail_url=data.get('thumbnail_url'),
                            description=data.get('description'),
                            channel_name=data.get('channel_name'),
                            published_at=data.get('published_at'),
                            is_live=bool(resolved.get('is_live')),
                            is_trending=False,
                            video_priority=base_priority,
                            language='te',
                            views_count=int(data.get('views_count') or 0),
                            likes_count=int(data.get('likes_count') or 0),
                            concurrent_viewers=int(data.get('concurrent_viewers') or 0),
                            duration_seconds=int(data.get('duration_seconds') or 0),
                            is_short=bool(data.get('is_short')),
                        )
                        to_create.append(inst)

                try:
                    if to_create:
                        NewsVideo.objects.bulk_create(to_create, batch_size=100)
                        created += len(to_create)
                except IntegrityError:
                    for inst in to_create:
                        try:
                            inst.save()
                            created += 1
                        except IntegrityError:
                            continue

                if to_update:
                    NewsVideo.objects.bulk_update(to_update, ['title', 'description', 'thumbnail_url', 'duration_seconds', 'is_short', 'views_count', 'likes_count', 'concurrent_viewers', 'video_priority', 'published_at', 'is_live'], batch_size=100)
                    updated += len(to_update)

            structured_log('info', 'fetch_latest_news_videos_complete', created=created, updated=updated)
            return {'status': 'success', 'created': created, 'updated': updated}
        except Exception as exc:
            structured_log('error', 'fetch_latest_news_videos_failed', error=str(exc))
            return {'status': 'failed', 'error': str(exc)}

    def run_trending_videos(self, task_self):
        """Fetch trending Telugu videos across trusted channels (recent + high views)."""
        import os
        import requests
        from datetime import datetime, timedelta
        from django.conf import settings as _settings
        from apps.articles.youtube_sources import YOUTUBE_CHANNELS
        from apps.articles.models import NewsVideo
        from apps.core.utils.logging import structured_log
        from django.db import IntegrityError

        mode = youtube_feed_mode(_settings)
        if mode == 'disabled':
            structured_log('info', 'fetch_trending_videos_disabled')
            return {'status': 'disabled', 'created': 0, 'updated': 0}

        api_key = getattr(_settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY')
        if not api_key:
            structured_log('warning', 'fetch_trending_videos_no_api_key')
            return {'status': 'skipped', 'created': 0}

        created = 0
        updated = 0
        try:
            # look back 3 days
            since = (datetime.utcnow() - timedelta(days=3)).isoformat() + 'Z'
            fetch_limit = _youtube_video_fetch_limit(_settings)
            fetched_items = 0
            for ch in _configured_youtube_channels(_settings, YOUTUBE_CHANNELS):
                if fetched_items >= fetch_limit:
                    break
                cid = ch.get('channel_id')
                if not cid:
                    structured_log('warning', 'youtube_channel_missing_id', channel=ch.get('name'))
                    continue
                remaining = fetch_limit - fetched_items
                params = {
                    'part': 'snippet',
                    'channelId': cid,
                    'type': 'video',
                    'publishedAfter': since,
                    'order': 'viewCount',
                    'maxResults': min(20, remaining),
                    'key': api_key,
                }
                try:
                    from apps.articles.http_client import get as http_get
                    resp = http_get('https://www.googleapis.com/youtube/v3/search', params=params, timeout=10, youtube_scope='trending_videos')
                    resp.raise_for_status()
                    items = (resp.json().get('items') or [])[:remaining]
                    fetched_items += len(items)
                except Exception as exc:
                    structured_log('warning', 'fetch_trending_videos_failed', channel=ch.get('name'), error=str(exc))
                    continue

                vids = []
                video_map = {}
                for it in items:
                    raw_id = it.get('id') or {}
                    vid = raw_id.get('videoId') if isinstance(raw_id, dict) else raw_id
                    if not vid:
                        continue
                    vid = str(vid)
                    snippet = it.get('snippet') or {}
                    title = snippet.get('title') or ''
                    desc = snippet.get('description') or ''
                    thumb = (snippet.get('thumbnails') or {}).get('high', {}).get('url') or ''
                    pub = snippet.get('publishedAt')
                    channel_name = snippet.get('channelTitle') or ch.get('name')
                    boost = _client_channel_boost(_settings, channel_name)
                    youtube_url = f'https://www.youtube.com/watch?v={vid}'
                    video_map[vid] = {
                        'title': title[:400], 'description': desc[:2000], 'thumbnail_url': thumb[:500], 'published_at': pub, 'channel_name': channel_name, 'youtube_url': youtube_url
                    }
                    vids.append(vid)

                existing = NewsVideo.objects.filter(youtube_video_id__in=vids)
                existing_map = {str(o.youtube_video_id): o for o in existing}

                to_create = []
                to_update = []
                for vid in vids:
                    data = video_map.get(vid)
                    # enrich data with stats
                    views = int(data.get('views_count') or 0)
                    likes = int(data.get('likes_count') or 0)
                    concurrent = int(data.get('concurrent_viewers') or 0)

                    # simple trending heuristic: high view counts or high concurrent viewers
                    auto_trending = (views > 50000) or (concurrent > 1000)

                    # detect breaking via title/description
                    try:
                        from apps.articles.video_priority_engine import detect_and_mark_breaking, compute_video_priority
                        is_breaking = detect_and_mark_breaking(type('X', (), data))
                    except Exception:
                        is_breaking = False

                    if vid in existing_map:
                        obj = existing_map[vid]
                        changed = False
                        # resolve live status and preserve existing True
                        from apps.articles.services import resolve_youtube_live_status
                        resolved = resolve_youtube_live_status(title=data.get('title') or '', concurrent_viewers=int(data.get('concurrent_viewers') or 0), search_item=None)
                        if resolved.get('is_live') and not getattr(obj, 'is_live', False):
                            obj.is_live = True
                            changed = True
                        if obj.title != data['title']:
                            obj.title = data['title']
                            changed = True
                        new_thumb = data.get('thumbnail_url')
                        if new_thumb:
                            if obj.thumbnail_url != new_thumb:
                                obj.thumbnail_url = new_thumb
                                changed = True
                        if obj.description != data['description']:
                            obj.description = data['description']
                            changed = True
                        # update stats
                        if getattr(obj, 'views_count', 0) != views:
                            obj.views_count = views
                            changed = True
                        if getattr(obj, 'likes_count', 0) != likes:
                            obj.likes_count = likes
                            changed = True
                        if getattr(obj, 'concurrent_viewers', 0) != concurrent:
                            obj.concurrent_viewers = concurrent
                            changed = True
                        if getattr(obj, 'duration_seconds', 0) != (data.get('duration_seconds') or 0):
                            obj.duration_seconds = int(data.get('duration_seconds') or 0)
                            changed = True
                        if getattr(obj, 'is_short', False) != bool(data.get('is_short')):
                            obj.is_short = bool(data.get('is_short'))
                            changed = True
                        if is_breaking and not obj.is_breaking:
                            obj.is_breaking = True
                            changed = True

                        # recompute priority
                        try:
                            obj.video_priority = compute_video_priority(obj) + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name'))
                        except Exception:
                            obj.video_priority = max(obj.video_priority, 300 + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name')))

                        if changed:
                            to_update.append(obj)
                    else:
                        try:
                            from apps.articles.video_priority_engine import compute_video_priority
                        except Exception:
                            compute_video_priority = lambda v: 300
                        # determine live status for new record
                        from apps.articles.services import resolve_youtube_live_status
                        resolved = resolve_youtube_live_status(title=data.get('title') or '', concurrent_viewers=int(data.get('concurrent_viewers') or 0), search_item=None)
                        vp = compute_video_priority(type('X', (), {'is_live': bool(resolved.get('is_live')), 'is_trending': auto_trending, 'is_breaking': is_breaking, 'published_at': data.get('published_at'), 'views_count': views})) + _client_channel_boost(_settings, data.get('channel_name') or ch.get('name'))
                        inst = NewsVideo(
                            title=data['title'],
                            youtube_video_id=vid,
                            youtube_url=data['youtube_url'],
                            thumbnail_url=data['thumbnail_url'],
                            description=data['description'],
                            channel_name=data['channel_name'],
                            published_at=data['published_at'],
                            is_live=bool(resolved.get('is_live')),
                            is_trending=bool(auto_trending),
                            is_breaking=bool(is_breaking),
                            views_count=views,
                            likes_count=likes,
                            concurrent_viewers=concurrent,
                            duration_seconds=int(data.get('duration_seconds') or 0),
                            is_short=bool(data.get('is_short')),
                            video_priority=vp,
                            language='te',
                        )
                        to_create.append(inst)

                try:
                    if to_create:
                        NewsVideo.objects.bulk_create(to_create, batch_size=100)
                        created += len(to_create)
                except IntegrityError:
                    for inst in to_create:
                        try:
                            inst.save()
                            created += 1
                        except IntegrityError:
                            continue

                if to_update:
                    NewsVideo.objects.bulk_update(to_update, ['title', 'description', 'thumbnail_url', 'views_count', 'likes_count', 'concurrent_viewers', 'duration_seconds', 'is_short', 'is_breaking', 'is_trending', 'video_priority', 'is_live'], batch_size=100)
                    updated += len(to_update)

            structured_log('info', 'fetch_trending_videos_complete', created=created, updated=updated)
            return {'status': 'success', 'created': created, 'updated': updated}
        except Exception as exc:
            structured_log('error', 'fetch_trending_videos_failed', error=str(exc))
            return {'status': 'failed', 'error': str(exc)}

    def run_refresh_trending_videos(self):
        """Scan NewsVideo rows and mark high-view items as trending.

        Production-safe: iterates via queryset iterator to avoid large memory spikes,
        logs progress, and implements simple retry/backoff on transient failures.
        """
        import time
        from apps.articles.models import NewsVideo
        from apps.core.utils.logging import structured_log

        max_attempts = 3
        backoff_base = 2
        attempt = 0

        while attempt < max_attempts:
            attempt += 1
            try:
                updated = 0
                qs = NewsVideo.objects.all().only('id', 'views_count', 'video_priority', 'is_trending')
                for v in qs.iterator():
                    try:
                        if (getattr(v, 'views_count', 0) or 0) > 10000:
                            v.is_trending = True
                            v.video_priority = max((v.video_priority or 0), 700)
                            v.save(update_fields=['is_trending', 'video_priority', 'updated_at'])
                            updated += 1
                    except Exception as item_exc:
                        structured_log('warning', 'refresh_trending_videos_item_failed', video_id=getattr(v, 'youtube_video_id', None), error=str(item_exc))
                        continue

                structured_log('info', 'refresh_trending_videos_complete', updated=updated)
                return {'status': 'success', 'updated': updated}

            except Exception as exc:
                structured_log('warning', 'refresh_trending_videos_attempt_failed', attempt=attempt, error=str(exc))
                if attempt >= max_attempts:
                    structured_log('error', 'refresh_trending_videos_failed', error=str(exc))
                    return {'status': 'failed', 'error': str(exc)}
                # simple exponential backoff
                time.sleep(backoff_base ** attempt)
                continue

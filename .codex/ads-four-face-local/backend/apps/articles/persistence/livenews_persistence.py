from __future__ import annotations

import logging

from django.db import IntegrityError

from apps.articles.models import LiveNews
from apps.articles.normalization import normalize_youtube_live_item
from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)


def delete_stale_livenews(current_video_ids: set[str] | None = None) -> int:
    """Delete LiveNews rows that are no longer returned by a successful live poll.

    This is intentionally called only after a successful YouTube response. Quota,
    cooldown, and network failures must preserve existing live rows.
    """
    current_video_ids = {str(video_id) for video_id in (current_video_ids or set()) if video_id}
    qs = LiveNews.objects.all()
    if current_video_ids:
        qs = qs.exclude(youtube_video_id__in=current_video_ids)
    deleted, _ = qs.delete()
    structured_log('info', 'LIVE_NEWS_STALE_DELETED', count=deleted)
    return int(deleted or 0)


def persist_livenews_items(
    items: list,
    *,
    fetched: int,
    skipped: int,
    title_max: int,
    channel_max: int,
    description_max: int,
    thumbnail_max: int,
    calculate_score,
) -> dict:
    """Persist normalized YouTube live items using the legacy task behavior."""
    video_map: dict[str, dict] = {}
    video_ids = []
    for item in items:
        try:
            raw_id = item.get('id') if isinstance(item, dict) else None
            video_id = None
            if isinstance(raw_id, dict):
                video_id = raw_id.get('videoId') or raw_id.get('id')
            else:
                video_id = raw_id
            if not video_id:
                continue
            video_id = str(video_id)
            video_ids.append(video_id)
            video_map[video_id] = item
        except Exception:
            continue

    if not video_ids:
        structured_log('info', 'fetch_live_news_no_valid_video_ids')
        return {'status': 'no_items', 'fetched': fetched, 'created': 0, 'updated': 0, 'skipped': 0}

    existing_qs = LiveNews.objects.filter(youtube_video_id__in=video_ids)
    existing_map = {str(obj.youtube_video_id): obj for obj in existing_qs}

    to_create = []
    to_update = []
    created = 0
    updated = 0

    for video_id in video_ids:
        item = video_map.get(video_id) or {}
        normalized_video = normalize_youtube_live_item(
            item,
            title_max=title_max,
            channel_max=channel_max,
            description_max=description_max,
            thumbnail_max=thumbnail_max,
        )

        title = normalized_video.get('title') or ''
        channel = normalized_video.get('channel_name') or 'Unknown'
        description = normalized_video.get('description') or ''
        thumbnail = normalized_video.get('thumbnail_url') or ''

        if not title:
            skipped += 1
            continue

        sort_order = normalized_video.get('sort_order') or calculate_score(title, channel)
        youtube_url = normalized_video.get('youtube_url') or f'https://www.youtube.com/watch?v={video_id}'

        if video_id in existing_map:
            obj = existing_map[video_id]
            try:
                obj.title = title
                obj.description = description
                if thumbnail:
                    obj.thumbnail_url = thumbnail
                obj.channel_name = channel
                obj.sort_order = sort_order
                obj.youtube_url = youtube_url
                try:
                    from django.utils import timezone as _tz

                    obj.updated_at = _tz.now()
                except Exception:
                    pass
                obj.is_active = True
            except Exception:
                pass
            to_update.append(obj)
        else:
            to_create.append(
                LiveNews(
                    youtube_video_id=video_id,
                    youtube_url=youtube_url,
                    title=title,
                    thumbnail_url=thumbnail,
                    channel_name=channel,
                    description=description,
                    is_active=True,
                    autoplay=False,
                    sort_order=sort_order,
                )
            )

    try:
        if to_create:
            LiveNews.objects.bulk_create(to_create, batch_size=100)
            created = len(to_create)
    except IntegrityError as exc:
        structured_log('error', 'bulk_create_integrity_error', error=str(exc))
        created = 0
        for inst in to_create:
            try:
                inst.save()
                created += 1
            except IntegrityError:
                continue
            except Exception as err:
                structured_log('error', 'create_record_failed', video_id=getattr(inst, 'youtube_video_id', None), error=str(err))

    try:
        if to_update:
            LiveNews.objects.bulk_update(
                to_update,
                ['title', 'description', 'thumbnail_url', 'channel_name', 'youtube_url', 'sort_order', 'updated_at', 'is_active'],
                batch_size=100,
            )
            updated = len(to_update)
    except Exception as exc:
        structured_log('error', 'bulk_update_failed', error=str(exc))
        updated = 0
        for obj in to_update:
            try:
                obj.save()
                updated += 1
            except Exception as err:
                structured_log('error', 'update_record_failed', video_id=getattr(obj, 'youtube_video_id', None), error=str(err))

    try:
        current_ids = set([str(item) for item in video_ids]) if video_ids else set()
        if current_ids:
            stale_deleted = delete_stale_livenews(current_ids)
        else:
            stale_deleted = 0
    except Exception:
        stale_deleted = 0

    logger.info({
        'message': 'youtube_fetch_complete',
        'created': created,
        'updated': updated,
        'skipped': skipped,
        'stale_deleted': stale_deleted,
    })

    return {'status': 'success', 'created': created, 'updated': updated, 'skipped': skipped, 'stale_deleted': stale_deleted}

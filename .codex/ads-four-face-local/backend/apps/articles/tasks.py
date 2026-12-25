"""Celery tasks for TTS generation and cleanup."""
from __future__ import annotations

import logging
import hashlib
import time
from datetime import timedelta

from celery import shared_task
from celery.result import AsyncResult
from celery.exceptions import MaxRetriesExceededError
from django.core.files.storage import default_storage
from django.utils import timezone

from apps.articles.services.tts_service import generate_tts_sync, TTSGenerationError
from apps.articles.models import TTSCache
from apps.core.utils.logging import structured_log
from django.utils import timezone
from datetime import date

from apps.articles.models import TTSMetrics
from django.conf import settings
import os
from requests.exceptions import RequestException
logger = logging.getLogger(__name__)

# Module-level flags for verbose per-item logging
try:
    RSS_VERBOSE = bool(getattr(settings, 'RSS_VERBOSE_LOGGING', getattr(settings, 'RSS_VERBOSE_LOGS', False)))
    DEBUG = bool(getattr(settings, 'DEBUG', False))
except Exception:
    RSS_VERBOSE = False
    DEBUG = False


def _parse_iso_duration_to_seconds(duration_str: str) -> int:
    """Parse ISO8601 duration to seconds. Use `isodate` when available, fallback to regex."""
    if not duration_str:
        return 0
    try:
        import isodate
        d = isodate.parse_duration(duration_str)
        # parse_duration may return timedelta or Duration
        try:
            return int(d.total_seconds())
        except Exception:
            # Duration has years/months not supported; best-effort
            return int(getattr(d, 'seconds', 0) or 0)
    except Exception:
        try:
            import re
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
        # Pillow not installed or network failed: fallback to false
        return False


def _normalize_newsapi_item(item: dict) -> dict:
    from apps.articles.normalization import normalize_newsapi_item

    return normalize_newsapi_item(item)


def _normalize_gnews_item(item: dict) -> dict:
    from apps.articles.normalization import normalize_gnews_item

    return normalize_gnews_item(item)


def _persist_normalized_items(normalized_items: list, default_category=None, categories_cache=None, mark_regional: bool = False, db_connection_initialized: bool = False):
    from apps.articles.persistence.article_persistence import persist_articles

    return persist_articles(
        normalized_items,
        default_category=default_category,
        categories_cache=categories_cache,
        mark_regional=mark_regional,
        db_connection_initialized=db_connection_initialized,
    )


def _run_timed_task(task_name: str, func):
    started = time.monotonic()
    try:
        result = func()
        structured_log('info', 'celery_task_completed', task=task_name, duration=time.monotonic() - started)
        return result
    except Exception as exc:
        structured_log('error', 'celery_task_failed', task=task_name, duration=time.monotonic() - started, error=str(exc))
        raise


@shared_task(name='apps.articles.tasks.fetch_youtube_shorts', bind=True, max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def fetch_youtube_shorts(self):
    from apps.articles.services.video_task_service import VideoTaskService

    return _run_timed_task('apps.articles.tasks.fetch_youtube_shorts', lambda: VideoTaskService().run_youtube_shorts(self))

@shared_task(bind=True, max_retries=3, soft_time_limit=180, time_limit=240)
def generate_tts_task(self, content: str, language: str = 'en', object_type: str = '', object_id=None, force_regenerate: bool = False, request_id: str | None = None):
    from apps.articles.services.tts_task_service import TTSTaskService

    return _run_timed_task('apps.articles.tasks.generate_tts_task', lambda: TTSTaskService().run(
        self,
        content=content,
        language=language,
        object_type=object_type,
        object_id=object_id,
        force_regenerate=force_regenerate,
        request_id=request_id,
    ))

@shared_task(
    name='apps.articles.tasks.fetch_external_news',
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def fetch_external_news(self):
    from apps.articles.services.external_news_service import ExternalNewsService

    return _run_timed_task('apps.articles.tasks.fetch_external_news', lambda: ExternalNewsService().run(self))

@shared_task(
    name='apps.articles.tasks.fetch_regional_rss_news',
    bind=True,
    max_retries=3,
    default_retry_delay=30,
)
def fetch_regional_rss_news(self):
    from apps.articles.services.rss_ingestion_service import RSSIngestionService

    return _run_timed_task('apps.articles.tasks.fetch_regional_rss_news', lambda: RSSIngestionService().run(self))

@shared_task(name='apps.articles.tasks.fetch_live_news', bind=True, max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def fetch_live_news(self):
    from apps.articles.services.livenews_service import LiveNewsService

    return _run_timed_task('apps.articles.tasks.fetch_live_news', lambda: LiveNewsService().run(self))

@shared_task(name='apps.articles.tasks.fetch_latest_news_videos', bind=True, max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def fetch_latest_news_videos(self):
    from apps.articles.services.video_task_service import VideoTaskService

    return _run_timed_task('apps.articles.tasks.fetch_latest_news_videos', lambda: VideoTaskService().run_latest_news_videos(self))

@shared_task(name='apps.articles.tasks.fetch_trending_videos', bind=True, max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def fetch_trending_videos(self):
    from apps.articles.services.video_task_service import VideoTaskService

    return _run_timed_task('apps.articles.tasks.fetch_trending_videos', lambda: VideoTaskService().run_trending_videos(self))

@shared_task(
    name='apps.articles.tasks.publish_scheduled_articles',
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    soft_time_limit=240,
    time_limit=300,
)
def publish_scheduled_articles(self):
    from apps.articles.services.publishing_service import PublishingService

    return _run_timed_task('apps.articles.tasks.publish_scheduled_articles', lambda: PublishingService().run(self))

@shared_task(name='apps.articles.tasks.refresh_trending', bind=True, max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def refresh_trending(self):
    from apps.articles.services.refresh_service import RefreshService

    return _run_timed_task('apps.articles.tasks.refresh_trending', lambda: RefreshService().run_trending(self))

@shared_task(name='apps.articles.tasks.refresh_trending_videos', max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def refresh_trending_videos():
    from apps.articles.services.video_task_service import VideoTaskService

    return _run_timed_task('apps.articles.tasks.refresh_trending_videos', lambda: VideoTaskService().run_refresh_trending_videos())


@shared_task(
    name='apps.articles.tasks.process_news_video_metadata',
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    soft_time_limit=120,
    time_limit=180,
)
def process_news_video_metadata(self, video_id: str, force_thumbnail: bool = False):
    from apps.articles.models import NewsVideo
    from apps.articles.services.video_processing_service import NewsVideoProcessingService

    def _run():
        video = NewsVideo.objects.filter(pk=video_id).first()
        if not video:
            structured_log('warning', 'news_video_processing_missing_video', video_id=str(video_id))
            return {'processed': False, 'reason': 'missing_video'}
        return NewsVideoProcessingService.process_news_video(video, force_thumbnail=force_thumbnail)

    return _run_timed_task('apps.articles.tasks.process_news_video_metadata', _run)

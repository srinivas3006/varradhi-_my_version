"""
Celery tasks for analytics and periodic aggregation.
"""
import logging
from datetime import datetime, time, timedelta

from celery import shared_task
from billiard.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.core.cache import cache
from django.db import connections
from django.db.models import Count
from django.utils import timezone
from django_redis import get_redis_connection

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name='apps.analytics.tasks.sync_view_counts_to_db',
)
def sync_view_counts_to_db(self):
    """
    Sync Redis-backed article view counters into PostgreSQL.
    """
    from apps.articles.models import Article

    try:
        redis_conn = get_redis_connection('default')
        keys = list(redis_conn.keys('incite:article:*:views'))
        keys.extend(redis_conn.keys('article:*:views'))
        synced = 0

        for key in keys:
            key_str = key.decode('utf-8') if isinstance(key, bytes) else str(key)
            try:
                if ':article:' in key_str:
                    article_id = key_str.split(':article:')[1].split(':views')[0]
                else:
                    article_id = key_str.split('article:')[1].split(':views')[0]
            except Exception:
                continue

            raw = redis_conn.get(key)
            count = int(raw.decode('utf-8') if isinstance(raw, bytes) else raw or 0)
            if count <= 0:
                continue

            updated = Article.objects.filter(id=article_id).update(view_count=count)
            if updated:
                synced += 1

        logger.info('Synced Redis view counters to DB for %d article(s).', synced)
        return synced

    except Exception as exc:
        logger.exception('Failed syncing view counts: %s', exc)
        raise self.retry(exc=exc)


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name='apps.analytics.tasks.compute_daily_stats',
)
def compute_daily_stats(self):
    """
    Compute daily article stats snapshots for analytics dashboard.
    """
    from apps.analytics.models import AnalyticsEvent, DailyArticleStats
    from apps.articles.models import Article
    from apps.bookmarks.models import Bookmark
    from apps.polls.models import UserVote

    try:
        target_date = timezone.localdate() - timedelta(days=1)
        start_dt = timezone.make_aware(datetime.combine(target_date, time.min))
        end_dt = start_dt + timedelta(days=1)

        bookmark_counts = dict(
            Bookmark.objects.filter(created_at__gte=start_dt, created_at__lt=end_dt)
            .values('article_id')
            .annotate(total=Count('id'))
            .values_list('article_id', 'total')
        )

        vote_counts = dict(
            UserVote.objects.filter(created_at__gte=start_dt, created_at__lt=end_dt)
            .values('poll__article_id')
            .annotate(total=Count('id'))
            .values_list('poll__article_id', 'total')
        )
        daily_view_counts = dict(
            AnalyticsEvent.objects.filter(
                occurred_at__gte=start_dt,
                occurred_at__lt=end_dt,
                event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
                article__isnull=False,
            )
            .values('article_id')
            .annotate(total=Count('id'))
            .values_list('article_id', 'total')
        )

        updated = 0
        for article in Article.objects.filter(status=Article.StatusChoice.PUBLISHED):
            DailyArticleStats.objects.update_or_create(
                article=article,
                date=target_date,
                defaults={
                    'views': daily_view_counts.get(article.id, 0),
                    'bookmarks_added': bookmark_counts.get(article.id, 0),
                    'poll_votes': vote_counts.get(article.id, 0),
                    'shares': 0,
                },
            )
            updated += 1

        logger.info('Computed daily stats for %d article(s) on %s.', updated, target_date)
        return updated

    except Exception as exc:
        logger.exception('Failed computing daily stats: %s', exc)
        raise self.retry(exc=exc)


@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    name='apps.analytics.tasks.decay_user_preferences',
)
def decay_user_preferences(self):
    """
    Decay user preference weights over time so stale interests fade naturally.
    """
    from apps.analytics.models import UserPreference

    try:
        decay_factor = 0.9
        floor = 0.05
        processed = 0

        for pref in UserPreference.objects.all().iterator():
            weights = pref.category_weights or {}
            decayed = {
                slug: round(float(weight) * decay_factor, 4)
                for slug, weight in weights.items()
                if float(weight) * decay_factor >= floor
            }
            pref.category_weights = decayed
            pref.top_categories = sorted(decayed.keys(), key=lambda key: decayed[key], reverse=True)[:10]
            pref.save(update_fields=['category_weights', 'top_categories', 'updated_at'])
            processed += 1

        logger.info('Decayed user preferences for %d user(s).', processed)
        return processed

    except Exception as exc:
        logger.exception('Failed decaying user preferences: %s', exc)
        raise self.retry(exc=exc)


@shared_task(
    name='apps.analytics.tasks.ingest_analytics_event',
    bind=True,
    max_retries=2,
    default_retry_delay=10,
    ignore_result=True,
)
def ingest_analytics_event(self, payload: dict):
    """Persist one normalized analytics event outside the request path."""
    try:
        import uuid
        from apps.analytics.services import AnalyticsEventService

        # Old queued messages have no ingestion key; retries retain the task ID.
        payload.setdefault('ingestion_id', str(uuid.uuid5(uuid.NAMESPACE_URL, f'analytics-task:{self.request.id}'))
                           if self.request.id else str(uuid.uuid4()))
        AnalyticsEventService.process_event(payload)
    except Exception as exc:
        logger.exception('Failed ingesting analytics event: %s', exc)
        raise self.retry(exc=exc)


@shared_task(
    name='apps.analytics.tasks.aggregate_analytics_events',
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def aggregate_analytics_events(self, period_type: str = 'hour', hours: int = 25):
    """Refresh recent canonical analytics aggregates for dashboards."""
    try:
        from apps.analytics.services import AnalyticsAggregationService

        since = timezone.now() - timedelta(hours=max(1, int(hours or 25)))
        return AnalyticsAggregationService.aggregate(period_type=period_type, since=since)
    except Exception as exc:
        logger.exception('Failed aggregating analytics events: %s', exc)
        raise self.retry(exc=exc)


@shared_task(
    name='apps.analytics.tasks.rebuild_interest_profiles',
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    soft_time_limit=240,
    time_limit=300,
)
def rebuild_interest_profiles(self, days: int = 30, limit: int | None = None):
    """Rebuild learned user/guest interest profiles from recent analytics events."""
    lock_key = 'analytics:rebuild-interest-profiles:lock'
    if not cache.add(lock_key, self.request.id or 'running', timeout=600):
        logger.warning('Skipped overlapping interest profile rebuild')
        return 0
    try:
        from apps.analytics.personalization import InterestProfileService

        since = timezone.now() - timedelta(days=max(1, int(days or 30)))
        effective_limit = limit or settings.ANALYTICS_PROFILE_REBUILD_EVENT_LIMIT
        return InterestProfileService.rebuild_profiles(since=since, limit=effective_limit)
    except SoftTimeLimitExceeded:
        connections.close_all()
        logger.error('Interest profile rebuild reached its soft time limit')
        return 0
    except Exception as exc:
        connections.close_all()
        logger.exception('Failed rebuilding interest profiles: %s', exc)
        raise self.retry(exc=exc)
    finally:
        cache.delete(lock_key)


@shared_task(
    name='apps.analytics.tasks.refresh_live_trends',
    bind=True,
    max_retries=2,
    default_retry_delay=30,
)
def refresh_live_trends(self, windows: list[str] | None = None, limit: int = 50):
    """Refresh live trend snapshots and Redis hot rankings."""
    try:
        from apps.analytics.trends import TrendDetectionService

        return TrendDetectionService.refresh_all(windows=windows, limit=limit)
    except Exception as exc:
        logger.exception('Failed refreshing live trends: %s', exc)
        raise self.retry(exc=exc)


@shared_task(name='apps.analytics.tasks.purge_old_analytics_events')
def purge_old_analytics_events(days: int | None = None):
    """Legacy task name retained; all runs use the guarded retention service."""
    from .retention import run_retention

    # Stale Beat rows/messages may still pass the previous 180-day default.
    return run_retention(execute=settings.ANALYTICS_RETENTION_DELETE_ENABLED,
                         event_days=max(185, int(days)) if days is not None else None)

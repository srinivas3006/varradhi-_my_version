from __future__ import annotations

import logging
from datetime import timedelta
from time import perf_counter

from celery import shared_task
from django.utils import timezone
from django.db import transaction, connection

from apps.core.models import RetentionPolicy
from apps.core import metrics

from apps.articles.models import NewsVideo
from apps.articles.models import Article

logger = logging.getLogger(__name__)


@shared_task(name='apps.core.tasks.run_retention_cleanup', bind=True)
def run_retention_cleanup(self):
    """Dynamic retention cleanup task driven by `RetentionPolicy`.

    - Respects `dry_run_mode` and `batch_delete_size`.
    - Deletes in batches and records metrics/logs.
    - Performs optional VACUUM ANALYZE when enabled.
    """
    start = perf_counter()
    metrics.CLEANUP_RUNS.inc()
    policy = RetentionPolicy.get_active()
    if not policy:
        logger.warning('retention_policy_loaded: no active retention policy found')
        return {'status': 'no_policy'}

    logger.info('retention_policy_loaded', extra={'policy_id': policy.id, 'active': policy.active})

    deleted_counts = {}

    try:
        # Videos: Shorts
        if policy.enable_video_cleanup:
            if policy.enable_video_cleanup and policy.shorts_retention_days is not None:
                cutoff = timezone.now() - timedelta(days=policy.shorts_retention_days)
                qs = NewsVideo.objects.filter(is_short=True, published_at__lt=cutoff)
                total = qs.count()
                logger.info('cleanup_started', extra={'scope': 'shorts', 'cutoff': str(cutoff), 'candidates': total})
                to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                if total and policy.dry_run_mode:
                    logger.info('dry_run_cleanup', extra={'scope': 'shorts', 'sample_ids': list(to_delete)[:20], 'would_delete': total})
                else:
                    deleted = 0
                    while to_delete:
                        with transaction.atomic():
                            ids = list(to_delete)
                            NewsVideo.objects.filter(pk__in=ids).delete()
                            deleted += len(ids)
                            metrics.RECORDS_DELETED.labels(model='newsvideo').inc(len(ids))
                        to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    deleted_counts['shorts'] = deleted
                    logger.info('cleanup_completed', extra={'scope': 'shorts', 'deleted': deleted})

            # Latest videos
            if policy.latest_video_retention_days is not None:
                cutoff = timezone.now() - timedelta(days=policy.latest_video_retention_days)
                qs = NewsVideo.objects.filter(is_short=False, is_trending=False, is_live=False, published_at__lt=cutoff)
                total = qs.count()
                logger.info('cleanup_started', extra={'scope': 'latest_videos', 'candidates': total})
                if total and policy.dry_run_mode:
                    sample_ids = list(qs.order_by('published_at').values_list('pk', flat=True)[:min(total, 50)])
                    logger.info('dry_run_cleanup', extra={'scope': 'latest_videos', 'sample_ids': sample_ids, 'would_delete': total})
                else:
                    deleted = 0
                    to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    while to_delete:
                        with transaction.atomic():
                            ids = list(to_delete)
                            NewsVideo.objects.filter(pk__in=ids).delete()
                            deleted += len(ids)
                            metrics.RECORDS_DELETED.labels(model='newsvideo').inc(len(ids))
                        to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    deleted_counts['latest_videos'] = deleted
                    logger.info('cleanup_completed', extra={'scope': 'latest_videos', 'deleted': deleted})

            # Trending videos
            if policy.trending_video_retention_days is not None:
                cutoff = timezone.now() - timedelta(days=policy.trending_video_retention_days)
                qs = NewsVideo.objects.filter(is_trending=True, published_at__lt=cutoff)
                total = qs.count()
                logger.info('cleanup_started', extra={'scope': 'trending_videos', 'candidates': total})
                if total and policy.dry_run_mode:
                    sample_ids = list(qs.order_by('published_at').values_list('pk', flat=True)[:min(total, 50)])
                    logger.info('dry_run_cleanup', extra={'scope': 'trending_videos', 'sample_ids': sample_ids, 'would_delete': total})
                else:
                    deleted = 0
                    to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    while to_delete:
                        with transaction.atomic():
                            ids = list(to_delete)
                            NewsVideo.objects.filter(pk__in=ids).delete()
                            deleted += len(ids)
                            metrics.RECORDS_DELETED.labels(model='newsvideo').inc(len(ids))
                        to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    deleted_counts['trending_videos'] = deleted
                    logger.info('cleanup_completed', extra={'scope': 'trending_videos', 'deleted': deleted})

            # Live videos (shorter retention, hours)
            if policy.live_video_retention_hours is not None:
                cutoff = timezone.now() - timedelta(hours=policy.live_video_retention_hours)
                qs = NewsVideo.objects.filter(is_live=True, published_at__lt=cutoff)
                total = qs.count()
                logger.info('cleanup_started', extra={'scope': 'live_videos', 'candidates': total})
                if total and policy.dry_run_mode:
                    sample_ids = list(qs.order_by('published_at').values_list('pk', flat=True)[:min(total, 50)])
                    logger.info('dry_run_cleanup', extra={'scope': 'live_videos', 'sample_ids': sample_ids, 'would_delete': total})
                else:
                    deleted = 0
                    to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    while to_delete:
                        with transaction.atomic():
                            ids = list(to_delete)
                            NewsVideo.objects.filter(pk__in=ids).delete()
                            deleted += len(ids)
                            metrics.RECORDS_DELETED.labels(model='newsvideo').inc(len(ids))
                        to_delete = qs.order_by('published_at').values_list('pk', flat=True)[:policy.batch_delete_size]
                    deleted_counts['live_videos'] = deleted
                    logger.info('cleanup_completed', extra={'scope': 'live_videos', 'deleted': deleted})

        # Only purge legacy-deleted articles after their deletion retention window.
        if policy.enable_article_cleanup:
            cutoff = timezone.now() - timedelta(days=policy.article_retention_days)
            qs = Article.all_objects.filter(deleted_at__lt=cutoff)
            if policy.batch_delete_size < 1:
                raise ValueError('Article cleanup batch_delete_size must be positive.')
            total = qs.count()
            logger.info('cleanup_started', extra={'scope': 'articles', 'candidates': total})
            if total and policy.dry_run_mode:
                sample_ids = list(qs.order_by('deleted_at', 'pk').values_list('pk', flat=True)[:min(total, 50)])
                logger.info('dry_run_cleanup', extra={'scope': 'articles', 'sample_ids': sample_ids, 'would_delete': total})
            else:
                deleted = 0
                deleted_counts['articles'] = 0
                while True:
                    with transaction.atomic():
                        ids = list(qs.select_for_update().order_by('deleted_at', 'pk')
                                   .values_list('pk', flat=True)[:policy.batch_delete_size])
                        if not ids:
                            break
                        _, per_model = qs.filter(pk__in=ids).delete()
                        if Article.all_objects.filter(pk__in=ids).exists():
                            raise RuntimeError('Article cleanup batch did not remove all selected rows.')
                        batch_deleted = per_model.get(Article._meta.label, 0)
                    deleted += batch_deleted
                    deleted_counts['articles'] = deleted
                    metrics.RECORDS_DELETED.labels(model='article').inc(batch_deleted)
                logger.info('cleanup_completed', extra={'scope': 'articles', 'deleted': deleted})

        # Cache cleanup
        if policy.enable_cache_cleanup:
            try:
                logger.info('cleanup_started', extra={'scope': 'cache'})
                # Invalidate known feed namespaces without scanning broad Redis patterns.
                try:
                    from apps.articles import feed_cache, video_feed_cache
                    from apps.feed.cache import invalidate_unified_feed

                    feed_cache.invalidate_all()
                    invalidate_unified_feed()
                    video_feed_cache.invalidate_video_feed()
                    video_feed_cache.invalidate_shorts_feed()
                except Exception:
                    logger.exception('cache_invalidation_failed')
                logger.info('cleanup_completed', extra={'scope': 'cache'})
            except Exception:
                logger.exception('cache_cleanup_failed')

        # DB optimization (VACUUM ANALYZE) — best-effort, only on Postgres
        if policy.enable_db_optimization:
            try:
                with connection.cursor() as cur:
                    cur.execute('VACUUM ANALYZE;')
                logger.info('db_optimization_completed')
            except Exception:
                logger.exception('db_optimization_failed')

    except Exception as exc:
        logger.exception('retention_cleanup_failed: %s', exc)
        raise
    finally:
        duration = perf_counter() - start
        metrics.CLEANUP_DURATION.observe(duration)
        logger.info('cleanup_summary', extra={'deleted_counts': deleted_counts, 'duration_seconds': duration})
    return {'status': 'completed', 'deleted': deleted_counts, 'duration_seconds': duration}

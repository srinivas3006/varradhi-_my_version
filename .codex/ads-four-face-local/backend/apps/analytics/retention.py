"""Bounded retention for disposable analytics records, never content/media."""
import logging
import threading
from contextlib import contextmanager
from datetime import timedelta
from time import monotonic

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Max, Min, Q
from django.utils import timezone

from apps.articles.models import ReadingHistory
from .models import AnalyticsAggregate, AnalyticsEvent, DailyArticleStats

logger = logging.getLogger(__name__)
_local_lock = threading.Lock()
_LOCK_ID = 746281935


@contextmanager
def retention_lock():
    # Session advisory locks require a direct/session-pooled PostgreSQL connection.
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [_LOCK_ID])
            acquired = cursor.fetchone()[0]
        try:
            yield acquired
        finally:
            if acquired:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_unlock(%s)', [_LOCK_ID])
    elif connection.vendor == 'sqlite' and settings.DEBUG:
        acquired = _local_lock.acquire(blocking=False)
        try:
            yield acquired
        finally:
            if acquired:
                _local_lock.release()
    else:
        raise RuntimeError('Retention execution requires PostgreSQL (SQLite is test/development only).')


@contextmanager
def bounded_transaction():
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('statement_timeout', '5000', true)")
                cursor.execute("SELECT set_config('lock_timeout', '1000', true)")
        yield


def targets(now, event_days=None):
    policies = (
        ('reading_history', ReadingHistory, 'created_at', settings.READING_HISTORY_RETENTION_DAYS, 90),
        ('analytics_events', AnalyticsEvent, 'occurred_at',
         max(int(event_days), settings.ANALYTICS_EVENT_RETENTION_DAYS) if event_days is not None
         else settings.ANALYTICS_EVENT_RETENTION_DAYS, 185),
        ('hourly_aggregates', AnalyticsAggregate, 'period_start', settings.ANALYTICS_HOURLY_RETENTION_DAYS, 90),
        ('summary_aggregates', AnalyticsAggregate, 'period_start', settings.ANALYTICS_SUMMARY_RETENTION_DAYS, 365),
        ('daily_article_stats', DailyArticleStats, 'date', settings.ANALYTICS_SUMMARY_RETENTION_DAYS, 365),
    )
    result = []
    for name, model, field, days, minimum in policies:
        if int(days) < minimum:
            raise ValueError(f'{name} retention must be at least {minimum} days.')
        cutoff = now - timedelta(days=int(days))
        cutoff = cutoff.date() if field == 'date' else cutoff
        qs = model.objects.filter(**{field + '__lt': cutoff})
        if model is AnalyticsEvent:
            # Preserve in-flight retries and newly ingested events with old timestamps.
            qs = qs.filter(created_at__lt=now - timedelta(days=7)).filter(
                Q(ingestion_id__isnull=True) | Q(profile_processed_at__isnull=False))
        elif model is AnalyticsAggregate:
            qs = qs.filter(period_type='hour') if name == 'hourly_aggregates' else qs.filter(
                period_type__in=['day', 'week', 'month'])
        result.append((name, model, field, cutoff, qs))
    return result


def audit_retention(*, now=None, event_days=None):
    now = now or timezone.now()
    rows = []
    sizes = {}
    for name, model, field, cutoff, qs in targets(now, event_days):
        with bounded_transaction():
            table = model._meta.db_table
            if table not in sizes and connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_total_relation_size(%s::regclass), pg_indexes_size(%s::regclass)',
                                   [table, table])
                    total, indexes = cursor.fetchone()
                    sizes[table] = {'total_bytes_including_indexes': total, 'index_bytes': indexes}
            span = model.objects.aggregate(oldest=Min(field), newest=Max(field))
            rows.append({'scope': name, 'table': table, 'cutoff': cutoff.isoformat(),
                         'total_table_rows': model.objects.count(), 'eligible_rows': qs.count(),
                         'oldest': span['oldest'].isoformat() if span['oldest'] else None,
                         'newest': span['newest'].isoformat() if span['newest'] else None})
    return {'status': 'dry_run', 'audit_time': now.isoformat(), 'scopes': rows,
            'table_sizes': sizes, 'note': 'Table totals/sizes may repeat across scopes; do not sum them.'}


def run_retention(*, execute=False, event_days=None):
    from apps.core.monitoring import record_retention

    try:
        report = _run_retention(execute=execute, event_days=event_days)
    except Exception:
        record_retention(failed=True, execute=execute)
        raise
    record_retention(report, execute=execute)
    return report


def _run_retention(*, execute=False, event_days=None):
    if not execute:
        report = audit_retention(event_days=event_days)
        logger.info('analytics_retention_audit %s', report)
        return report
    if not settings.ANALYTICS_RETENTION_DELETE_ENABLED:
        raise ValueError('Deletion disabled. Review dry-run and backups before enabling ANALYTICS_RETENTION_DELETE_ENABLED.')
    batch_size = settings.ANALYTICS_RETENTION_BATCH_SIZE
    max_rows = settings.ANALYTICS_RETENTION_MAX_ROWS
    max_seconds = settings.ANALYTICS_RETENTION_MAX_SECONDS
    if not 1 <= batch_size <= 1000 or not 1 <= max_rows <= 100000 or not 1 <= max_seconds <= 120:
        raise ValueError('Invalid retention batch/row/time budget.')
    now = timezone.now()
    scopes = targets(now, event_days)
    started = monotonic()
    report = {'status': 'completed', 'started_at': now.isoformat(), 'deleted': {}, 'deleted_total': 0}
    try:
        with retention_lock() as acquired:
            if not acquired:
                logger.warning('analytics_retention_skipped_overlap')
                return {'status': 'skipped_overlap'}
            for name, model, field, cutoff, qs in scopes:
                report['deleted'][name] = 0
                while report['deleted_total'] < max_rows and monotonic() - started < max_seconds:
                    with bounded_transaction():
                        ids = list(qs.order_by(field, 'pk').values_list('pk', flat=True)[
                            :min(batch_size, max_rows - report['deleted_total'])])
                        if not ids:
                            break
                        # Preserve the eligibility filter if concurrent processing changes a row.
                        _, counts = qs.filter(pk__in=ids).delete()
                        deleted = counts.get(model._meta.label, 0)
                    report['deleted'][name] += deleted
                    report['deleted_total'] += deleted
                    from apps.core.monitoring import record_retention_batch
                    record_retention_batch(name, deleted)
                    if not deleted:
                        raise RuntimeError(f'No progress deleting {name}.')
                if report['deleted_total'] >= max_rows or monotonic() - started >= max_seconds:
                    report['status'] = 'budget_reached'
                    break
    except Exception:
        report['status'] = 'failed'
        logger.exception('analytics_retention_failed committed_progress=%s', report)
        raise
    report['duration_seconds'] = round(monotonic() - started, 3)
    logger.info('analytics_retention_summary %s', report)
    return report

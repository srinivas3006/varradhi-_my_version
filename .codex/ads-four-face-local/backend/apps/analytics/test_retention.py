import json
from contextlib import contextmanager
from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models.query import QuerySet
from django.utils import timezone

from apps.articles.models import Article, ArticleMedia, ReadingHistory
from apps.categories.models import Category
from .models import AnalyticsAggregate, AnalyticsEvent, DailyArticleStats
from .retention import run_retention
from .tasks import purge_old_analytics_events

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def policy(settings):
    settings.DEBUG = True
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = False
    settings.ANALYTICS_EVENT_RETENTION_DAYS = 185
    settings.READING_HISTORY_RETENTION_DAYS = 90
    settings.ANALYTICS_HOURLY_RETENTION_DAYS = 90
    settings.ANALYTICS_SUMMARY_RETENTION_DAYS = 365
    settings.ANALYTICS_RETENTION_BATCH_SIZE = 2
    settings.ANALYTICS_RETENTION_MAX_ROWS = 100
    settings.ANALYTICS_RETENTION_MAX_SECONDS = 60


def event(days=200, **attrs):
    row = AnalyticsEvent.objects.create(event_type='article_open',
        occurred_at=timezone.now() - timedelta(days=days), **attrs)
    AnalyticsEvent.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(days=days))
    return row


@pytest.fixture
def article():
    category = Category.objects.create(name='Retention', slug='retention')
    row = Article(title='Keep content', slug='keep-content', category=category, status='published')
    Article.all_objects.bulk_create([row])
    return row


def test_command_defaults_to_audit_and_never_deletes():
    row = event()
    output = StringIO()
    call_command('analytics_retention', stdout=output)
    report = json.loads(output.getvalue())
    assert report['status'] == 'dry_run'
    assert next(r for r in report['scopes'] if r['scope'] == 'analytics_events')['eligible_rows'] == 1
    assert AnalyticsEvent.objects.filter(pk=row.pk).exists()


def test_execute_requires_explicit_server_flag():
    event()
    with pytest.raises(CommandError, match='Deletion disabled'):
        call_command('analytics_retention', execute=True)
    assert AnalyticsEvent.objects.count() == 1


def test_audit_remains_read_only_even_when_server_enabled(settings):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    event()
    assert run_retention()['status'] == 'dry_run'
    assert AnalyticsEvent.objects.count() == 1


def test_batches_preserve_reporting_window_and_inflight_ingestion(settings):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    old = [event() for _ in range(5)]
    processed = event(ingestion_id=uuid4(), profile_processed_at=timezone.now())
    unprocessed = event(ingestion_id=uuid4())
    recent = event(days=180)
    newly_ingested = event()
    AnalyticsEvent.objects.filter(pk=newly_ingested.pk).update(created_at=timezone.now())
    result = run_retention(execute=True)
    assert result['deleted']['analytics_events'] == 6
    assert not AnalyticsEvent.objects.filter(pk__in=[r.pk for r in old] + [processed.pk]).exists()
    assert set(AnalyticsEvent.objects.values_list('pk', flat=True)) == {
        unprocessed.pk, recent.pk, newly_ingested.pk}
    assert run_retention(execute=True)['deleted_total'] == 0


def test_timestamp_cutoff_is_strict(monkeypatch, settings):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    now = timezone.now()
    row = event(days=185)
    AnalyticsEvent.objects.filter(pk=row.pk).update(occurred_at=now - timedelta(days=185))
    monkeypatch.setattr('apps.analytics.retention.timezone.now', lambda: now)
    assert run_retention(execute=True)['deleted_total'] == 0


def test_history_and_summary_purge_never_deletes_content(settings, article, django_user_model):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    user = django_user_model.objects.create_user(email='retention@example.com', password='test')
    history = ReadingHistory.objects.create(user=user, article=article)
    ReadingHistory.objects.filter(pk=history.pk).update(created_at=timezone.now() - timedelta(days=91))
    retained_history = ReadingHistory.objects.create(user=user, article=article)
    media = ArticleMedia.objects.create(article=article, media_type='image', url='https://example.com/keep.jpg')
    old_date = timezone.localdate() - timedelta(days=366)
    DailyArticleStats.objects.create(article=article, date=old_date)
    DailyArticleStats.objects.create(article=article, date=timezone.localdate())
    for period, days in [('hour', 91), ('day', 366), ('week', 366), ('month', 366), ('day', 100)]:
        AnalyticsAggregate.objects.create(period_type=period, period_start=timezone.now() - timedelta(days=days),
            event_type='article_open', event_count=12)
    result = run_retention(execute=True)
    assert result['deleted_total'] == 6
    assert ReadingHistory.objects.get().pk == retained_history.pk
    assert DailyArticleStats.objects.count() == AnalyticsAggregate.objects.count() == 1
    assert Article.objects.filter(pk=article.pk).exists()
    assert ArticleMedia.objects.filter(pk=media.pk).exists()
    assert django_user_model.objects.filter(pk=user.pk).exists()


def test_global_row_budget(settings):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    settings.ANALYTICS_RETENTION_MAX_ROWS = 3
    for _ in range(5):
        event()
    report = run_retention(execute=True)
    assert report['status'] == 'budget_reached'
    assert report['deleted_total'] == 3
    assert AnalyticsEvent.objects.count() == 2


def test_overlap_skips_without_deleting(settings, monkeypatch):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    event()

    @contextmanager
    def locked():
        yield False

    monkeypatch.setattr('apps.analytics.retention.retention_lock', locked)
    assert run_retention(execute=True)['status'] == 'skipped_overlap'
    assert AnalyticsEvent.objects.count() == 1


def test_failure_propagates_and_releases_lock(settings, monkeypatch):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    event()
    original = QuerySet.delete

    def fail(self):
        if self.model is AnalyticsEvent:
            raise RuntimeError('simulated deletion failure')
        return original(self)

    monkeypatch.setattr(QuerySet, 'delete', fail)
    with pytest.raises(RuntimeError, match='simulated'):
        run_retention(execute=True)
    assert AnalyticsEvent.objects.count() == 1
    monkeypatch.setattr(QuerySet, 'delete', original)
    assert run_retention(execute=True)['deleted_total'] == 1


@pytest.mark.parametrize('name,value', [('ANALYTICS_EVENT_RETENTION_DAYS', 90),
    ('READING_HISTORY_RETENTION_DAYS', 30), ('ANALYTICS_HOURLY_RETENTION_DAYS', 30),
    ('ANALYTICS_SUMMARY_RETENTION_DAYS', 90)])
def test_short_policies_fail_closed(settings, name, value):
    setattr(settings, name, value)
    with pytest.raises(ValueError, match='at least'):
        run_retention()


def test_legacy_beat_arguments_use_guarded_service():
    event()
    result = purge_old_analytics_events.run(180)
    assert result['status'] == 'dry_run'
    assert AnalyticsEvent.objects.count() == 1


def test_time_budget_stops_before_deletion(settings, monkeypatch):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    event()
    ticks = iter([0, 61, 61, 61])
    monkeypatch.setattr('apps.analytics.retention.monotonic', lambda: next(ticks))
    assert run_retention(execute=True)['status'] == 'budget_reached'
    assert AnalyticsEvent.objects.count() == 1


def test_later_failure_keeps_prior_batch_committed(settings, monkeypatch):
    settings.ANALYTICS_RETENTION_DELETE_ENABLED = True
    for _ in range(4):
        event()
    original = QuerySet.delete
    calls = 0

    def fail_second_batch(self):
        nonlocal calls
        if self.model is AnalyticsEvent:
            calls += 1
            if calls == 2:
                raise RuntimeError('second batch failed')
        return original(self)

    monkeypatch.setattr(QuerySet, 'delete', fail_second_batch)
    with pytest.raises(RuntimeError, match='second batch'):
        run_retention(execute=True)
    assert AnalyticsEvent.objects.count() == 2
    monkeypatch.setattr(QuerySet, 'delete', original)
    assert run_retention(execute=True)['deleted_total'] == 2


@pytest.mark.django_db(transaction=True)
def test_postgres_lock_excludes_another_connection():
    from concurrent.futures import ThreadPoolExecutor
    from django.db import connection, connections
    from .retention import retention_lock

    if connection.vendor != 'postgresql':
        pytest.skip('PostgreSQL session advisory lock test')

    def acquire_elsewhere():
        try:
            with retention_lock() as acquired:
                return acquired
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with retention_lock() as acquired:
            assert acquired
            assert pool.submit(acquire_elsewhere).result(timeout=20) is False
        assert pool.submit(acquire_elsewhere).result(timeout=20) is True

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db.models.query import QuerySet
from django.utils import timezone

from apps.articles.models import Article, ArticleMedia
from apps.categories.models import Category
from apps.core.tasks import run_retention_cleanup

pytestmark = pytest.mark.django_db


@pytest.fixture
def policy(monkeypatch):
    policy = SimpleNamespace(id=1, active=True, enable_video_cleanup=False, enable_article_cleanup=True,
        article_retention_days=90, batch_delete_size=2, dry_run_mode=False,
        enable_cache_cleanup=False, enable_db_optimization=False)
    monkeypatch.setattr('apps.core.tasks.RetentionPolicy.get_active', lambda: policy)
    return policy


@pytest.fixture
def article_factory():
    category = Category.objects.create(name='Retention', slug='retention')
    sequence = 0

    def create(*, deleted_days=None, status='published', created_days=200):
        nonlocal sequence
        sequence += 1
        article = Article(title=f'Retention {sequence}', slug=f'retention-{sequence}', category=category,
            status=status, deleted_at=timezone.now() - timedelta(days=deleted_days) if deleted_days is not None else None)
        Article.all_objects.bulk_create([article])
        Article.all_objects.filter(pk=article.pk).update(created_at=timezone.now() - timedelta(days=created_days))
        return article
    return create


def test_only_old_deletions_are_purged_and_cascade_counts_are_not_inflated(policy, article_factory):
    eligible = [article_factory(deleted_days=100) for _ in range(5)]
    retained = [article_factory(status=status) for status in ('published', 'draft', 'archived')]
    retained.append(article_factory(deleted_days=1))
    ArticleMedia.objects.bulk_create([
        ArticleMedia(article=eligible[0], media_type='image', url='https://example.com/image.jpg'),
        ArticleMedia(article=eligible[0], media_type='image', url='https://example.com/image2.jpg'),
    ])
    result = run_retention_cleanup.run()
    assert result['status'] == 'completed'
    assert result['deleted']['articles'] == 5
    assert not Article.all_objects.filter(pk__in=[a.pk for a in eligible]).exists()
    assert Article.all_objects.filter(pk__in=[a.pk for a in retained]).count() == len(retained)
    assert not ArticleMedia.objects.exists()


def test_dry_run_preserves_all_rows(policy, article_factory, monkeypatch):
    policy.dry_run_mode = True
    article = article_factory(deleted_days=100)
    article_factory()
    info = Mock()
    monkeypatch.setattr('apps.core.tasks.logger.info', info)
    result = run_retention_cleanup.run()
    assert result['status'] == 'completed'
    assert Article.all_objects.count() == 2
    dry_run = next(call.kwargs['extra'] for call in info.call_args_list if call.args[0] == 'dry_run_cleanup')
    assert dry_run['would_delete'] == 1
    assert dry_run['sample_ids'] == [article.pk]


def test_no_candidates_returns_zero_and_preserves_live_article(policy, article_factory):
    article_factory()
    result = run_retention_cleanup.run()
    assert result['deleted']['articles'] == 0
    assert Article.objects.count() == 1


def test_no_progress_raises_instead_of_looping_or_reporting_completed(policy, article_factory, monkeypatch):
    article = article_factory(deleted_days=100)
    delete = Mock(return_value=(0, {}))
    monkeypatch.setattr(QuerySet, 'delete', delete)
    with pytest.raises(RuntimeError, match='did not remove all selected rows'):
        run_retention_cleanup.run()
    assert delete.call_count == 1
    assert Article.all_objects.filter(pk=article.pk).exists()


def test_delete_failure_propagates_and_preserves_batch(policy, article_factory, monkeypatch):
    article = article_factory(deleted_days=100)
    monkeypatch.setattr(QuerySet, 'delete', Mock(side_effect=RuntimeError('simulated delete failure')))
    with pytest.raises(RuntimeError, match='simulated delete failure'):
        run_retention_cleanup.run()
    assert Article.all_objects.filter(pk=article.pk).exists()


def test_partial_no_progress_rolls_back_the_entire_batch(policy, article_factory, monkeypatch):
    articles = [article_factory(deleted_days=100) for _ in range(2)]
    original_delete = QuerySet.delete

    def partial_delete(queryset):
        return original_delete(queryset.filter(pk=articles[0].pk))

    monkeypatch.setattr(QuerySet, 'delete', partial_delete)
    with pytest.raises(RuntimeError, match='did not remove all selected rows'):
        run_retention_cleanup.run()
    assert Article.all_objects.filter(pk__in=[a.pk for a in articles]).count() == 2


def test_zero_batch_size_is_rejected(policy, article_factory):
    policy.batch_delete_size = 0
    article = article_factory(deleted_days=100)
    with pytest.raises(ValueError, match='must be positive'):
        run_retention_cleanup.run()
    assert Article.all_objects.filter(pk=article.pk).exists()


def test_missing_policy_returns_no_policy(monkeypatch):
    monkeypatch.setattr('apps.core.tasks.RetentionPolicy.get_active', lambda: None)
    assert run_retention_cleanup.run() == {'status': 'no_policy'}

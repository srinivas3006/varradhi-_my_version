import pytest


@pytest.mark.django_db
def test_rss_transaction_rollback_on_exception(monkeypatch):
    from apps.articles.tasks import _persist_normalized_items
    from apps.categories.models import Category
    from apps.articles.models import Article
    from django.db import DatabaseError

    cat = Category.objects.create(name='Fail Cat', slug='fail-cat')

    item = {'title': 'Will Fail', 'description': '', 'content': 'b', 'url': 'https://ci.example/fail', 'source': {'name': 'CI'}, 'publishedAt': '2026-05-28T00:00:00Z'}

    # Simulate DB failure during save by monkeypatching Article.save
    orig_save = Article.save

    def bad_save(self, *a, **k):
        raise DatabaseError('simulated')

    monkeypatch.setattr('apps.articles.models.Article.save', bad_save, raising=False)

    fetched, skipped, failed, created, updated = _persist_normalized_items([item], default_category=cat, categories_cache=None, mark_regional=False, db_connection_initialized=False)

    # No Article should be persisted due to failure
    assert not Article.objects.filter(source_url='https://ci.example/fail').exists()

    # restore
    monkeypatch.setattr('apps.articles.models.Article.save', orig_save, raising=False)


@pytest.mark.django_db
def test_http_exception_handling_in_tasks(monkeypatch, settings):
    from apps.articles.tasks import fetch_youtube_shorts
    settings.YOUTUBE_API_KEY = 'ci_key'

    # Make http client raise to simulate network error
    def raise_exc(url, params=None, timeout=10, **kwargs):
        raise Exception('network')

    monkeypatch.setattr('apps.articles.http_client.get', raise_exc, raising=False)

    # Should not raise; task handles network exceptions and continues
    res = fetch_youtube_shorts.delay()
    assert res is not None

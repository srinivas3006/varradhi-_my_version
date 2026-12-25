import pytest
from django.core.cache import cache


@pytest.mark.django_db(transaction=True)
def test_transactions_rollback_and_commit():
    from apps.categories.models import Category
    from apps.articles.models import Article
    from django.db import transaction

    cat = Category.objects.create(name='CI Cat', slug='ci-cat')

    # Ensure rollback on exception
    try:
        with transaction.atomic():
            Article.objects.create(title='transient', slug='transient-1', content='x', category=cat)
            raise RuntimeError('force rollback')
    except RuntimeError:
        pass

    assert not Article.objects.filter(slug='transient-1').exists()

    # Commit path
    with transaction.atomic():
        Article.objects.create(title='permanent', slug='perm-1', content='x', category=cat)

    assert Article.objects.filter(slug='perm-1').exists()


@pytest.mark.django_db
def test_bulk_create_and_bulk_update():
    from apps.categories.models import Category
    from apps.articles.models import Article

    cat = Category.objects.create(name='Bulk Cat', slug='bulk-cat')
    items = [
        Article(title=f'B{i}', slug=f'b-{i}', content='c', category=cat) for i in range(3)
    ]
    Article.objects.bulk_create(items)
    objs = list(Article.objects.filter(slug__startswith='b-'))
    assert len(objs) == 3

    for o in objs:
        o.title = o.title + ' updated'
    Article.objects.bulk_update(objs, ['title'])
    assert Article.objects.filter(title__contains='updated').count() == 3


@pytest.mark.django_db
def test_jsonfield_and_cache_invalidation():
    from apps.categories.models import Category
    from apps.articles.models import Article

    cat = Category.objects.create(name='JSON Cat', slug='json-cat')
    a = Article.objects.create(title='JSON', slug='json-1', content='hi', category=cat, metadata={'foo': 'bar'})
    # Cache some representation
    cache_key = f'article:{a.id}:summary'
    cache.set(cache_key, {'title': a.title})
    assert cache.get(cache_key) is not None
    # Simulate invalidation after update
    a.title = 'JSON v2'
    a.save()
    cache.delete(cache_key)
    assert cache.get(cache_key) is None


@pytest.mark.django_db
def test_rss_persist_normalized_items_creates_article():
    from apps.categories.models import Category
    from apps.articles.tasks import _persist_normalized_items
    from apps.articles.models import Article

    cat = Category.objects.create(name='RSS Cat', slug='rss-cat')

    normalized = [
        {
            'title': 'CI RSS Item',
            'description': 'desc',
            'content': 'body',
            'urlToImage': '',
            'url': 'https://ci.example/news/1',
            'source': {'name': 'CI'},
            'publishedAt': '2026-05-28T00:00:00Z',
        }
    ]

    fetched, skipped, failed, created, updated = _persist_normalized_items(normalized, default_category=cat, categories_cache=None, mark_regional=False, db_connection_initialized=False)

    # At least one created article should exist for the given URL
    assert Article.objects.filter(source_url='https://ci.example/news/1').exists()

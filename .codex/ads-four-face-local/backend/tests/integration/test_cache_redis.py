import pytest


@pytest.mark.django_db
def test_cache_write_invalidation():
    from apps.categories.models import Category
    from apps.articles.models import Article
    from django.core.cache import cache

    cat = Category.objects.create(name='Cache Cat', slug='cache-cat')
    a = Article.objects.create(title='CacheMe', slug='cache-1', content='x', category=cat)

    key = f'article:{a.id}:summary'
    cache.set(key, {'title': a.title})
    assert cache.get(key) is not None

    # Update article and ensure cache invalidation via signal
    a.title = 'CacheMe v2'
    a.save()
    # Signal handler in tests should have invalidated; ensure key removed
    assert cache.get(key) is None

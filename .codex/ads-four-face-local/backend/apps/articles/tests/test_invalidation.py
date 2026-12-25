import pytest
from django.core.cache import cache

from apps.articles.models import Article
from apps.articles import feed_cache
from apps.articles.services import ArticleService


@pytest.mark.django_db
def test_invalidate_on_publish(default_category):
    cache.clear()
    # create draft article
    a = Article.objects.create(
        title='Test Publish',
        slug='test-publish',
        content='content',
        category=default_category,
        status=Article.StatusChoice.DRAFT,
        language='en',
    )

    # prime cache for region
    feed_cache.set_cached_feed({'x': 1}, state='Telangana', district='Hyderabad', page=1, page_size=10, lang='en')
    key = feed_cache.make_cache_key('Telangana', 'Hyderabad', 1, 10, 'en')
    assert cache.get(key) is not None

    # publish article -> invalidation should run
    ArticleService.publish_article(a)

    # cache should be cleared for region
    assert cache.get(key) is None


@pytest.mark.django_db
def test_invalidate_for_article_delete(default_category):
    cache.clear()
    a = Article.objects.create(
        title='ToDelete',
        slug='to-delete',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        state='Telangana',
        district='Hyderabad',
        language='en',
    )

    feed_cache.set_cached_feed({'foo': 'bar'}, state='Telangana', district='Hyderabad', page=1, page_size=10, lang='en')
    key = feed_cache.make_cache_key('Telangana', 'Hyderabad', 1, 10, 'en')
    assert cache.get(key) is not None

    a.delete()
    assert cache.get(key) is None

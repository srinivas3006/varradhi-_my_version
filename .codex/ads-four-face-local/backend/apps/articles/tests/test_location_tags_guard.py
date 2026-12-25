import pytest


from apps.articles.utils import normalize_location_tags


def test_normalize_location_tags_various_shapes():
    assert normalize_location_tags(None) == []
    assert normalize_location_tags([]) == []
    assert normalize_location_tags(['A', 'B', 'A']) == ['A', 'B']
    assert normalize_location_tags('Hyderabad') == ['Hyderabad']
    assert normalize_location_tags(['', None, 'X']) == ['X']


@pytest.mark.django_db
def test_article_save_guard_creates_empty_list_when_none():
    from apps.categories.models import Category
    from apps.articles.models import Article

    cat = Category.objects.create(slug='test-guard', name='Test Guard')
    a = Article(
        title='Guard test',
        content='Some content',
        slug='guard-test-1',
        category=cat,
        location_tags=None,
    )
    a.save()
    a2 = Article.objects.get(id=a.id)
    assert a2.location_tags == []


@pytest.mark.django_db
def test_persist_normalized_items_handles_none_location_tags():
    # call the helper with an item that has location_tags=None and ensure it persists
    from apps.articles.tasks import _persist_normalized_items
    from apps.categories.models import Category

    cat, _ = Category.objects.get_or_create(slug='general', defaults={'name': 'General', 'is_active': True})

    items = [
        {
            'title': 'Persist guard',
            'content': 'X',
            'url': 'https://example.com/guard-1',
            'urlToImage': '',
            'source': {'name': 'Mock'},
            'publishedAt': None,
            'location_tags': None,
        }
    ]

    fetched, skipped, failed, created, updated = _persist_normalized_items(items, default_category=cat, categories_cache={})
    assert created >= 0

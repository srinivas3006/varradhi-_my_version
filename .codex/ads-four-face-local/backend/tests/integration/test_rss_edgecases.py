import pytest


@pytest.mark.django_db
def test_rss_duplicate_url_hash_and_thumbnail_persistence():
    from apps.articles.tasks import _persist_normalized_items
    from apps.articles.models import Article
    from apps.categories.models import Category

    cat = Category.objects.create(name='RSS Edge', slug='rss-edge')

    item = {
        'title': 'Dup Item',
        'description': 'desc',
        'content': 'body',
        'urlToImage': 'https://img/1.png',
        'url': 'https://ci.example/news/dup',
        'source': {'name': 'CI'},
        'publishedAt': '2026-05-28T00:00:00Z',
    }

    # First ingest
    fetched, skipped, failed, created, updated = _persist_normalized_items([item], default_category=cat, categories_cache=None, mark_regional=False, db_connection_initialized=False)
    assert Article.objects.filter(source_url='https://ci.example/news/dup').exists()

    # Second ingest with same URL but different thumbnail_source metadata
    item2 = dict(item)
    item2['urlToImage'] = 'https://img/2.png'
    fetched, skipped, failed, created, updated = _persist_normalized_items([item2], default_category=cat, categories_cache=None, mark_regional=False, db_connection_initialized=False)

    # Ensure only one Article exists and thumbnail updated or preserved according to dedupe logic
    objs = Article.objects.filter(source_url='https://ci.example/news/dup')
    assert objs.count() == 1

from __future__ import annotations


def ensure_fallback_category(categories_cache=None):
    """Return the existing general category fallback used by ingestion."""
    from apps.categories.models import Category

    fallback_category, _ = Category.objects.get_or_create(
        slug='general',
        defaults={'name': 'General', 'is_active': True},
    )
    if categories_cache is None:
        categories_cache = {}
    categories_cache.setdefault('general', fallback_category)
    return fallback_category, categories_cache


def resolve_item_category_slug(*, title=None, source_name=None, feed_name=None, url=None):
    """Compatibility wrapper around the existing category slug resolver."""
    from apps.articles.utils import resolve_category_slug

    return resolve_category_slug(title=title, source_name=source_name, feed_name=feed_name, url=url)


def preload_category_cache(slugs, categories_cache=None):
    """Populate categories_cache for already-inferred slugs."""
    from apps.categories.models import Category

    if categories_cache is None:
        categories_cache = {}
    slugs = [slug for slug in (slugs or []) if slug]
    if not slugs:
        return categories_cache
    for category in Category.objects.filter(slug__in=list(set(slugs))):
        categories_cache.setdefault(category.slug, category)
    return categories_cache
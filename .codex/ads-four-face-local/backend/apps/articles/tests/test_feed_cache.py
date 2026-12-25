import pytest
from django.core.cache import cache

from apps.articles import feed_cache, video_feed_cache
from apps.categories.cache import invalidate_category_cache
from apps.core import metrics


@pytest.mark.django_db
def test_cache_miss_and_hit():
    cache.clear()
    state = 'Telangana'
    district = 'Hyderabad'
    page = 1
    page_size = 20
    lang = 'en'

    region_label = f"{state.lower()}:{district.lower()}"
    miss_label = metrics.FEED_CACHE_MISSES.labels(region=region_label)
    hit_label = metrics.FEED_CACHE_HITS.labels(region=region_label)

    before_miss = miss_label._value.get()
    before_hit = hit_label._value.get()

    # first call -> miss
    assert feed_cache.get_cached_feed(state=state, district=district, page=page, page_size=page_size, lang=lang) is None
    assert miss_label._value.get() == before_miss + 1

    # set and second call -> hit
    payload = {'items': [1, 2, 3]}
    feed_cache.set_cached_feed(payload, state=state, district=district, page=page, page_size=page_size, lang=lang)
    assert feed_cache.get_cached_feed(state=state, district=district, page=page, page_size=page_size, lang=lang) == payload
    assert hit_label._value.get() == before_hit + 1


@pytest.mark.django_db
def test_page_and_region_isolation():
    cache.clear()
    payload_a = {'items': ['a']}
    payload_b = {'items': ['b']}

    # Different pages should not collide
    feed_cache.set_cached_feed(payload_a, state='Telangana', district='Hyderabad', page=1, page_size=10, lang='en')
    feed_cache.set_cached_feed(payload_b, state='Telangana', district='Hyderabad', page=2, page_size=10, lang='en')
    assert feed_cache.get_cached_feed(state='Telangana', district='Hyderabad', page=1, page_size=10, lang='en') == payload_a
    assert feed_cache.get_cached_feed(state='Telangana', district='Hyderabad', page=2, page_size=10, lang='en') == payload_b

    # Different regions should not collide
    feed_cache.set_cached_feed({'v': 1}, state='Andhra Pradesh', district='Vizag', page=1, page_size=10, lang='en')
    assert feed_cache.get_cached_feed(state='Telangana', district='Hyderabad', page=1, page_size=10, lang='en') == payload_a
    assert feed_cache.get_cached_feed(state='Andhra Pradesh', district='Vizag', page=1, page_size=10, lang='en') == {'v': 1}


@pytest.mark.django_db
def test_video_feed_invalidation_removes_video_keys_only():
    cache.clear()
    cache.set('video_feed|cursor=|lang=en|ps=20', {'items': [1]}, timeout=60)
    cache.set('unrelated:key', 'keep', timeout=60)

    video_feed_cache.invalidate_video_feed()

    assert cache.get('video_feed|cursor=|lang=en|ps=20') is None
    assert cache.get('unrelated:key') == 'keep'


@pytest.mark.django_db
def test_category_cache_invalidation_does_not_clear_unrelated_keys():
    cache.clear()
    cache.set('api/v1/categories/list', ['general'], timeout=60)
    cache.set('unrelated:key', 'keep', timeout=60)

    invalidate_category_cache()

    assert cache.get('api/v1/categories/list') is None
    assert cache.get('unrelated:key') == 'keep'

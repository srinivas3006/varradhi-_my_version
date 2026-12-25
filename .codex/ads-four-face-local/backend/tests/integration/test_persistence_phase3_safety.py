import pytest
import requests

from django.core.cache import cache
from django.db import IntegrityError
from django.utils import timezone

from apps.articles.models import Article, Blog, LiveNews
from apps.categories.models import Category


class FakeResp:
    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self._json = json_data or {}
        self.text = text

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code and self.status_code >= 400:
            raise requests.HTTPError(f'status {self.status_code}')


def _item(url, title='Persisted Item', **overrides):
    item = {
        'title': title,
        'description': 'summary',
        'content': 'content body',
        'url': url,
        'urlToImage': 'https://img.example/item.jpg',
        'source': {'name': 'Phase3 Source'},
        'publishedAt': '2026-05-30T10:00:00Z',
        'language': 'en',
    }
    item.update(overrides)
    return item


@pytest.mark.django_db
def test_article_bulk_upsert_create_update_duplicate_location_tags_and_category_fallback():
    from apps.articles.tasks import _persist_normalized_items

    Category.objects.get_or_create(slug='general', defaults={'name': 'General', 'is_active': True})

    created_result = _persist_normalized_items(
        [_item('https://phase3.example/upsert', location_tags=None)],
        default_category=None,
        categories_cache=None,
        mark_regional=False,
        db_connection_initialized=False,
    )

    assert created_result[0] == 1
    assert created_result[3] == 1
    article = Article.objects.get(source_url='https://phase3.example/upsert')
    assert article.category.slug == 'general'
    assert article.location_tags == []

    updated_result = _persist_normalized_items(
        [_item('https://phase3.example/upsert', title='Persisted Item Updated', location_tags=['Hyderabad'])],
        default_category=None,
        categories_cache=None,
        mark_regional=False,
        db_connection_initialized=False,
    )

    assert updated_result[0] == 1
    assert updated_result[4] == 1
    assert Article.objects.filter(source_url='https://phase3.example/upsert').count() == 1
    article.refresh_from_db()
    assert article.title == 'Persisted Item Updated'
    assert article.location_tags == ['Hyderabad']


@pytest.mark.django_db
def test_article_native_bulk_upsert_path_create_and_update(monkeypatch):
    from apps.articles.tasks import _persist_normalized_items

    cat = Category.objects.create(slug='phase3-native', name='Phase3 Native')
    original_bulk_create = Article.objects.bulk_create
    calls = []

    def spy_bulk_create(objs, *args, **kwargs):
        calls.append({
            'count': len(objs),
            'update_conflicts': kwargs.get('update_conflicts'),
            'unique_fields': kwargs.get('unique_fields'),
            'update_fields': kwargs.get('update_fields'),
        })
        return original_bulk_create(objs, *args, **kwargs)

    monkeypatch.setattr(Article.objects, 'bulk_create', spy_bulk_create)

    created_result = _persist_normalized_items(
        [_item('https://phase3.example/native-upsert', title='Native Create', location_tags=None)],
        default_category=cat,
        categories_cache=None,
        mark_regional=True,
        db_connection_initialized=True,
    )

    assert created_result[0] == 1
    assert created_result[3] == 1
    assert calls[-1]['update_conflicts'] is True
    assert calls[-1]['unique_fields'] == ['url_hash']
    assert 'title' in calls[-1]['update_fields']

    article = Article.objects.get(source_url='https://phase3.example/native-upsert')
    assert article.title == 'Native Create'
    assert article.is_regional is True
    assert article.location_tags == []

    updated_result = _persist_normalized_items(
        [_item('https://phase3.example/native-upsert', title='Native Update', location_tags=['Telangana'])],
        default_category=cat,
        categories_cache=None,
        mark_regional=True,
        db_connection_initialized=True,
    )

    assert updated_result[0] == 1
    assert updated_result[4] == 1
    assert Article.objects.filter(source_url='https://phase3.example/native-upsert').count() == 1
    article.refresh_from_db()
    assert article.title == 'Native Update'
    assert article.location_tags == ['Telangana']


@pytest.mark.django_db
def test_article_native_upsert_failure_uses_transactional_fallback(monkeypatch):
    from apps.articles.tasks import _persist_normalized_items

    cat = Category.objects.create(slug='phase3-native-fallback', name='Phase3 Native Fallback')

    def fail_bulk_create(*args, **kwargs):
        raise RuntimeError('native upsert unavailable')

    monkeypatch.setattr(Article.objects, 'bulk_create', fail_bulk_create)

    result = _persist_normalized_items(
        [
            _item('https://phase3.example/native-fallback-1', title='Native Fallback One'),
            _item('https://phase3.example/native-fallback-2', title='Native Fallback Two'),
        ],
        default_category=cat,
        categories_cache=None,
        mark_regional=False,
        db_connection_initialized=True,
    )

    assert result[0] == 2
    assert result[3] == 2
    assert Article.objects.filter(source_url__startswith='https://phase3.example/native-fallback-').count() == 2


@pytest.mark.django_db
def test_article_fallback_save_path_persists_when_native_upsert_fails(monkeypatch):
    from apps.articles.tasks import _persist_normalized_items

    cat = Category.objects.create(slug='phase3-fallback', name='Phase3 Fallback')

    def fail_bulk_create(*args, **kwargs):
        raise RuntimeError('force native upsert failure')

    monkeypatch.setattr(Article.objects, 'bulk_create', fail_bulk_create)

    result = _persist_normalized_items(
        [
            _item('https://phase3.example/fallback-1', title='Fallback One'),
            _item('https://phase3.example/fallback-2', title='Fallback Two'),
        ],
        default_category=cat,
        categories_cache=None,
        mark_regional=False,
        db_connection_initialized=False,
    )

    assert result[0] == 2
    assert result[3] == 2
    assert Article.objects.filter(source_url__startswith='https://phase3.example/fallback-').count() == 2


@pytest.mark.django_db
def test_article_fallback_save_mid_batch_exception_rolls_back(monkeypatch):
    from apps.articles.tasks import _persist_normalized_items

    cat = Category.objects.create(slug='phase3-rollback', name='Phase3 Rollback')

    def fail_bulk_create(*args, **kwargs):
        raise RuntimeError('force fallback path')

    original_save = Article.save
    save_calls = {'count': 0}

    def fail_second_save(self, *args, **kwargs):
        if str(getattr(self, 'source_url', '')).startswith('https://phase3.example/rollback-'):
            save_calls['count'] += 1
            if save_calls['count'] == 2:
                raise RuntimeError('mid batch fallback failure')
        return original_save(self, *args, **kwargs)

    monkeypatch.setattr(Article.objects, 'bulk_create', fail_bulk_create)
    monkeypatch.setattr(Article, 'save', fail_second_save)

    _persist_normalized_items(
        [
            _item('https://phase3.example/rollback-1', title='Rollback One'),
            _item('https://phase3.example/rollback-2', title='Rollback Two'),
        ],
        default_category=cat,
        categories_cache=None,
        mark_regional=False,
        db_connection_initialized=False,
    )

    assert save_calls['count'] == 2
    assert Article.objects.filter(source_url__startswith='https://phase3.example/rollback-').count() == 0


@pytest.mark.django_db
def test_article_signals_reconnect_after_failed_fallback(monkeypatch):
    from apps.articles.tasks import _persist_normalized_items

    cat = Category.objects.create(slug='phase3-signal', name='Phase3 Signal')

    def fail_bulk_create(*args, **kwargs):
        raise RuntimeError('force fallback path')

    original_save = Article.save

    def fail_persist_save(self, *args, **kwargs):
        if str(getattr(self, 'source_url', '')).startswith('https://phase3.example/signal-fail'):
            raise RuntimeError('signal reconnect failure path')
        return original_save(self, *args, **kwargs)

    calls = []
    monkeypatch.setattr(Article.objects, 'bulk_create', fail_bulk_create)
    monkeypatch.setattr(Article, 'save', fail_persist_save)
    monkeypatch.setattr('apps.articles.feed_cache.invalidate_for_article', lambda article: calls.append(article.id))

    _persist_normalized_items(
        [_item('https://phase3.example/signal-fail', title='Signal Fail')],
        default_category=cat,
        categories_cache=None,
        mark_regional=False,
        db_connection_initialized=False,
    )

    article = Article.objects.create(
        title='Signal Reconnected',
        slug='phase3-signal-reconnected',
        content='content',
        category=cat,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        source_url='https://phase3.example/signal-reconnected',
    )

    assert article.id in calls


@pytest.mark.django_db
def test_article_signal_disable_enable_is_idempotent(monkeypatch):
    from apps.articles import signals as article_signals

    cat = Category.objects.create(slug='phase3-signal-idempotent', name='Phase3 Signal Idempotent')
    calls = []
    monkeypatch.setattr('apps.articles.feed_cache.invalidate_for_article', lambda article: calls.append(article.id))

    article_signals.disable_article_signals()
    article_signals.disable_article_signals()
    article_signals.enable_article_signals()
    article_signals.enable_article_signals()

    article = Article.objects.create(
        title='Signal Idempotent',
        slug='phase3-signal-idempotent',
        content='content',
        category=cat,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        source_url='https://phase3.example/signal-idempotent',
    )

    assert calls == [article.id]


@pytest.mark.django_db
def test_live_news_persistence_create_update_stale_and_cooldown_preserve(monkeypatch, settings):
    settings.YOUTUBE_API_KEY = 'phase3-key'
    stale = LiveNews.objects.create(
        youtube_video_id='phase3_stale',
        youtube_url='https://www.youtube.com/watch?v=phase3_stale',
        title='Stale',
        channel_name='Old',
        thumbnail_url='https://img.example/stale.jpg',
        is_active=True,
    )
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'name': 'Phase3 Channel', 'channel_id': 'phase3_channel'}],
    )

    def success_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if params.get('channelId') == 'phase3_channel':
            return FakeResp(json_data={'items': [{
                'id': {'videoId': 'phase3_live'},
                'snippet': {
                    'title': 'LIVE Phase3',
                    'description': 'first',
                    'channelTitle': 'Phase3 Channel',
                    'publishedAt': timezone.now().isoformat(),
                    'thumbnails': {'high': {'url': 'https://img.example/live-1.jpg'}},
                },
            }]})
        return FakeResp(json_data={'items': []})

    monkeypatch.setattr('apps.articles.http_client.get', success_get)
    from apps.articles.tasks import fetch_live_news

    result = fetch_live_news()
    assert result['status'] == 'success'
    live = LiveNews.objects.get(youtube_video_id='phase3_live')
    assert live.title == 'LIVE Phase3'
    assert not LiveNews.objects.filter(id=stale.id).exists()

    def update_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if params.get('channelId') == 'phase3_channel':
            return FakeResp(json_data={'items': [{
                'id': {'videoId': 'phase3_live'},
                'snippet': {
                    'title': 'LIVE Phase3 Updated',
                    'description': 'second',
                    'channelTitle': 'Phase3 Channel',
                    'publishedAt': timezone.now().isoformat(),
                    'thumbnails': {'high': {'url': 'https://img.example/live-2.jpg'}},
                },
            }]})
        return FakeResp(json_data={'items': []})

    monkeypatch.setattr('apps.articles.http_client.get', update_get)
    result = fetch_live_news()
    assert result['status'] == 'success'
    live.refresh_from_db()
    assert live.title == 'LIVE Phase3 Updated'
    assert live.thumbnail_url == 'https://img.example/live-2.jpg'

    def cooldown_get(url, params=None, timeout=None, **kwargs):
        return FakeResp(status_code=403, json_data={}, text='Quota exceeded')

    monkeypatch.setattr('apps.articles.http_client.get', cooldown_get)
    result = fetch_live_news()
    assert result['status'] == 'cooldown_preserved'
    live.refresh_from_db()
    assert live.is_active is True


@pytest.mark.django_db
def test_scheduled_publish_article_and_blog_transitions_and_cache(monkeypatch):
    cat = Category.objects.create(slug='phase3-schedule', name='Phase3 Schedule')
    due = timezone.now() - timezone.timedelta(minutes=1)
    article = Article.objects.create(
        title='Phase3 Scheduled Article',
        slug='phase3-scheduled-article',
        content='article',
        category=cat,
        status=Article.StatusChoice.SCHEDULED,
        scheduled_at=due,
        language='en',
    )
    blog = Blog.objects.create(
        title='Phase3 Scheduled Blog',
        slug='phase3-scheduled-blog',
        content='blog',
        category=cat,
        is_published=False,
        scheduled_at=due,
    )
    calls = []
    monkeypatch.setattr('apps.articles.feed_cache.invalidate_for_article', lambda article: calls.append(article.id))

    from apps.articles.tasks import publish_scheduled_articles

    publish_scheduled_articles()

    article.refresh_from_db()
    blog.refresh_from_db()
    assert article.status == Article.StatusChoice.PUBLISHED
    assert article.scheduled_at is None
    assert article.published_at is not None
    assert blog.is_published is True
    assert blog.published_at is not None
    assert article.id in calls


@pytest.mark.django_db
def test_article_signal_cache_side_effects_for_save_and_delete():
    cache.clear()
    cat = Category.objects.create(slug='phase3-cache-signal', name='Phase3 Cache Signal')
    article = Article.objects.create(
        title='Phase3 Cache Signal',
        slug='phase3-cache-signal',
        content='content',
        category=cat,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
    )

    feed_key = 'feed:national:all:lang:en:cat:all:page:1:size:20'
    article_key = f'article:{article.id}:summary'
    cache.set(feed_key, {'ids': [str(article.id)]}, 300)
    cache.set(article_key, {'summary': 'old'}, 300)

    article.title = 'Phase3 Cache Signal Updated'
    article.save(update_fields=['title', 'updated_at'])

    assert cache.get(feed_key) is None
    assert cache.get(article_key) is None

    cache.set(feed_key, {'ids': [str(article.id)]}, 300)
    cache.set(article_key, {'summary': 'old'}, 300)
    article.delete()

    assert cache.get(feed_key) is None
    assert cache.get(article_key) is None

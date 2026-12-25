from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article
from apps.articles.serializers import ArticleCreateSerializer
from apps.categories.models import Category
from apps.feed.services.top_stories_service import TopStoriesService
from apps.feed.top_stories_cache import VERSION_KEY
from apps.ugc.models import UserNewsSubmission
from apps.feed.tests.test_most_viewed_api import _article, _ugc, _open

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(django_user_model):
    cache.clear()
    user = django_user_model.objects.create_user(email='top-stories@example.com', password='test-pass')
    category = Category.objects.create(name='Top Stories', slug='top-stories')
    return user, category


def fetch(**params):
    response = APIClient().get('/api/v1/feed/top-stories/', {'lang': 'te', **params})
    assert response.status_code == 200, response.content
    return response.json()['data']


def test_editorial_priority_then_automatic_fallback(setup):
    user, category = setup
    article = _article(category, 'Article highlight', is_top_story=True, top_story_priority=10)
    submission = _ugc(user, 'UGC highlight', is_top_story=True, top_story_priority=20)
    ordinary = _article(category, 'Popular article')
    for index in range(5):
        _open(article=ordinary, guest_hash=str(index))
    data = fetch()
    assert [row['id'] for row in data] == [str(submission.pk), str(article.pk), str(ordinary.pk)]
    assert data[0]['metadata']['top_story_reason'] == 'editorial'
    assert data[-1]['metadata']['top_story_reason'] == 'popular_recent'
    assert 'slug' in data[1]['metadata']
    assert 'period_view_count' not in data[0]
    assert len({(row['type'], row['id']) for row in data}) == len(data)


def test_expiry_is_live_without_waiting_for_cache(setup):
    _, category = setup
    now = timezone.now()
    article = _article(category, 'Old highlight', published_at=now - timedelta(days=8),
                       is_top_story=True, top_story_expires_at=now + timedelta(seconds=10))
    assert fetch()[0]['id'] == str(article.pk)
    with patch('django.utils.timezone.now', return_value=now + timedelta(seconds=11)):
        assert fetch() == []


def test_fallback_freshness_and_unique_readers(setup):
    user, category = setup
    now = timezone.now()
    recent = _article(category, 'New story', published_at=now - timedelta(hours=1))
    older = _ugc(user, 'Old story', published_at=now - timedelta(hours=20))
    for _ in range(10):
        _open(submission=older, guest_hash='same-reader', occurred_at=now)
    _open(article=recent, guest_hash='reader', occurred_at=now)
    _open(article=recent, occurred_at=now - timedelta(days=2), guest_hash='too-old')
    _open(submission=older, user=user, occurred_at=now)
    with patch('django.utils.timezone.now', return_value=now):
        data = fetch()
    assert data[0]['id'] == str(recent.pk)
    assert data[0]['metadata']['top_story_score'] == round(6 / (1 + 1 / 6), 4)


def test_visibility_language_and_future_publications(setup):
    user, category = setup
    global_article = _article(category, 'Global')
    local = _article(category, 'District', coverage_level='district', state='Telangana', district='Vikarabad',
                     is_top_story=True, top_story_priority=100)
    local_ugc = _ugc(user, 'District citizen', state='Telangana', district='Vikarabad',
                     media_metadata={'publication_level': 'district'}, is_top_story=True)
    _article(category, 'Draft', status='draft', is_top_story=True)
    _article(category, 'Future', published_at=timezone.now() + timedelta(days=1), is_top_story=True)
    _article(category, 'English', language='en', is_top_story=True)
    _ugc(user, 'Rejected', status=UserNewsSubmission.Status.REJECTED, is_top_story=True)
    assert {row['id'] for row in fetch()} == {str(global_article.pk)}
    assert {row['id'] for row in fetch(state='Telangana', district='Vikarabad')} == {
        str(global_article.pk), str(local.pk), str(local_ugc.pk),
    }
    assert {row['title'] for row in fetch(lang='all')} == {'Global', 'English'}


def test_cached_fallback_rechecks_status_and_location(setup):
    _, category = setup
    article = _article(category, 'Visible')
    assert fetch()
    # Bulk updates intentionally bypass save signals; hydration must still be safe.
    Article.objects.filter(pk=article.pk).update(status='draft')
    assert fetch() == []


def test_cache_invalidation_on_commit(setup, django_capture_on_commit_callbacks):
    _, category = setup
    article = _article(category, 'Editable')
    fetch()
    before = cache.get(VERSION_KEY)
    with django_capture_on_commit_callbacks(execute=True):
        article.is_top_story = True
        article.save(update_fields=['is_top_story', 'updated_at'])
    assert cache.get(VERSION_KEY) != before
    assert fetch()[0]['metadata']['is_top_story'] is True


@pytest.mark.parametrize('limit', ['bad', '0', '21', '-1'])
def test_invalid_limit(setup, limit):
    assert APIClient().get('/api/v1/feed/top-stories/', {'limit': limit}).status_code == 400


def test_empty_and_limit_and_existing_flags_unchanged(setup):
    _, category = setup
    assert fetch() == []
    cache.clear()
    featured = _article(category, 'Featured only', is_featured=True, published_at=timezone.now() - timedelta(hours=2))
    pin = _article(category, 'Explicit highlight', is_top_story=True, top_story_priority=2)
    data = fetch(limit=1)
    assert [row['id'] for row in data] == [str(pin.pk)]
    featured.refresh_from_db()
    assert featured.is_featured is True
    assert featured.is_top_story is False


@pytest.mark.parametrize('kind', ['article', 'ugc'])
def test_admin_update_and_validation(setup, django_user_model, kind):
    user, category = setup
    admin = django_user_model.objects.create_user(email='top-admin@example.com', password='test-pass', is_admin=True)
    client = APIClient()
    client.force_authenticate(admin)
    obj = _article(category, 'Admin story') if kind == 'article' else _ugc(user, 'Admin citizen')
    url = f'/admin/api/articles/{obj.pk}/' if kind == 'article' else f'/admin/api/ugc/submissions/{obj.pk}/'
    expiry = (timezone.now() + timedelta(hours=2)).isoformat()
    response = client.patch(url, {'is_top_story': True, 'top_story_priority': 99,
                                  'top_story_expires_at': expiry}, format='json')
    assert response.status_code == 200, response.content
    obj.refresh_from_db()
    assert obj.is_top_story is True
    assert obj.top_story_priority == 99
    assert response.json()['data']['top_story_priority'] == 99
    for payload in ({'top_story_priority': 1001}, {'top_story_priority': -1},
                    {'top_story_expires_at': (timezone.now() - timedelta(hours=1)).isoformat()}):
        assert client.patch(url, payload, format='json').status_code == 400
    client.force_authenticate(user)
    assert client.patch(url, {'is_top_story': False}, format='json').status_code == 403


def test_contributor_cannot_set_editorial_highlights(setup):
    user, _ = setup
    serializer = ArticleCreateSerializer(data={'is_top_story': True}, context={
        'request': SimpleNamespace(user=user),
    }, partial=True)
    assert not serializer.is_valid()
    assert 'is_top_story' in serializer.errors


def test_automatic_pool_is_bounded(setup):
    _, category = setup
    for index in range(3):
        _article(category, f'Bounded {index}')
    with patch.object(TopStoriesService, 'CANDIDATES_PER_SOURCE', 2):
        assert len(fetch()) == 2


def test_fallback_cache_reuses_ranking_but_not_content_payload(setup):
    _, category = setup
    article = _article(category, 'Cached ranking')
    service = TopStoriesService()
    with patch.object(service, '_fallback', wraps=service._fallback) as rank:
        service.get_items(language='te')
        Article.objects.filter(pk=article.pk).update(title='Fresh title')
        items = service.get_items(language='te')
        assert rank.call_count == 1
        assert items[0]['title'] == 'Fresh title'


def test_old_fallback_excluded_but_old_pin_allowed(setup):
    user, category = setup
    old = timezone.now() - timedelta(days=8)
    _article(category, 'Too old', published_at=old)
    pin = _ugc(user, 'Old but important', published_at=old, is_top_story=True)
    assert [row['id'] for row in fetch()] == [str(pin.pk)]


def test_blocked_ugc_is_not_a_top_story(setup):
    user, _ = setup
    from apps.ugc.models import UGCUserProfile

    UGCUserProfile.objects.update_or_create(user=user, defaults={'is_blocked_uploader': True})
    _ugc(user, 'Blocked citizen', is_top_story=True)
    assert fetch() == []


def test_scoped_editor_can_manage_own_module_only(setup):
    user, category = setup
    user.admin_modules = ['articles']
    user.save(update_fields=['admin_modules'])
    article = _article(category, 'Scoped article')
    submission = _ugc(user, 'Scoped citizen')
    client = APIClient()
    client.force_authenticate(user)
    assert client.patch(f'/admin/api/articles/{article.pk}/', {
        'is_top_story': True,
    }, format='json').status_code == 200
    assert client.patch(f'/admin/api/ugc/submissions/{submission.pk}/', {
        'is_top_story': True,
    }, format='json').status_code == 403

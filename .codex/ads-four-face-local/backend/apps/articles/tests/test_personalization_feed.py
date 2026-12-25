import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import UserPreference
from apps.articles.models import Article, ReadingHistory, RecommendationStats
from apps.articles.selectors import get_feed_queryset
from apps.articles.services import ArticleService
from apps.articles.services.recommendation import get_recommendations_for_user
from apps.bookmarks.models import Bookmark
from apps.categories.models import Category


def _article(category, title, **overrides):
    return Article.objects.create(
        title=title,
        slug=overrides.pop('slug', title.lower().replace(' ', '-')),
        summary=f'{title} summary',
        content=f'{title} body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=overrides.pop('published_at', timezone.now()),
        language=overrides.pop('language', 'en'),
        **overrides,
    )


@pytest.mark.django_db
def test_feed_without_lang_uses_authenticated_user_preference():
    cache.clear()
    category = Category.objects.create(name='General', slug='general')
    user = get_user_model().objects.create_user(
        email='language-user@example.com',
        password='pass12345',
        preferred_language='te',
    )
    english = _article(category, 'English Story', slug='english-story', language='en')
    telugu = _article(category, 'Telugu Story', slug='telugu-story', language='te')

    client = APIClient()
    client.force_authenticate(user=user)
    response = client.get('/api/v1/articles/feed/')

    assert response.status_code == 200
    slugs = {item['slug'] for item in response.json()['data']}
    assert slugs == {telugu.slug}

    telugu_response = client.get('/api/v1/articles/feed/', {'lang': 'te'})

    assert telugu_response.status_code == 200
    assert [item['slug'] for item in telugu_response.json()['data']] == [telugu.slug]

    all_response = client.get('/api/v1/articles/feed/', {'lang': 'all'})
    assert {item['slug'] for item in all_response.json()['data']} == {
        english.slug,
        telugu.slug,
    }


@pytest.mark.django_db
def test_feed_ranking_combines_preference_bookmark_history_and_recommendation_signals():
    cache.clear()
    sports = Category.objects.create(name='Sports', slug='sports')
    politics = Category.objects.create(name='Politics', slug='politics')
    user = get_user_model().objects.create_user(email='ranking-user@example.com', password='pass12345')
    now = timezone.now()
    preferred = _article(sports, 'Preferred Sports', priority_score=0, published_at=now - timezone.timedelta(minutes=5))
    other = _article(politics, 'Other Politics', priority_score=100, published_at=now)

    UserPreference.objects.create(user=user, category_weights={'sports': 1.0})
    Bookmark.objects.create(user=user, article=preferred)
    ReadingHistory.objects.create(user=user, article=preferred)
    RecommendationStats.objects.create(
        date=timezone.localdate(),
        article=preferred,
        impressions=100,
        clicks=100,
        dwell_seconds=3600,
    )

    qs = get_feed_queryset(user=user, language='en')
    rows = list(qs[:2])
    slugs = [row.slug for row in rows]
    scores = {row.slug: float(getattr(row, 'feed_score', 0.0)) for row in rows}

    assert slugs == [other.slug, preferred.slug]
    assert scores[preferred.slug] > scores[other.slug]


@pytest.mark.django_db
def test_authenticated_feed_api_keeps_newest_first_with_personalization_score():
    cache.clear()
    sports = Category.objects.create(name='Sports API', slug='sports-api')
    politics = Category.objects.create(name='Politics API', slug='politics-api')
    user = get_user_model().objects.create_user(email='feed-api-ranking@example.com', password='pass12345')
    now = timezone.now()
    preferred = _article(
        sports,
        'Preferred API Sports',
        priority_score=0,
        published_at=now - timezone.timedelta(hours=1),
    )
    fresh = _article(
        politics,
        'Fresh API Politics',
        priority_score=0,
        published_at=now,
    )
    UserPreference.objects.create(user=user, category_weights={'sports-api': 10.0})

    client = APIClient()
    client.force_authenticate(user=user)
    response = client.get('/api/v1/articles/feed/', {'lang': 'en'})

    assert response.status_code == 200
    assert response.json()['data'][0]['slug'] == fresh.slug


@pytest.mark.django_db
def test_location_aware_recommendations_prefer_local_cold_start_articles():
    cache.clear()
    category = Category.objects.create(name='Local', slug='local')
    user = get_user_model().objects.create_user(email='local-rec@example.com', password='pass12345')
    user.location_district = 'Hyderabad'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_district', 'location_state'])
    local = _article(category, 'Local Hyderabad', district='Hyderabad', state='Telangana', view_count=1)
    _article(category, 'Popular Elsewhere', district='Vizag', state='Andhra Pradesh', view_count=50000)

    recommendations = get_recommendations_for_user(user, limit=2)

    assert recommendations[0].id == local.id


def test_article_view_counter_uses_syncable_redis_key():
    cache.clear()
    article_id = '00000000-0000-0000-0000-000000000001'

    ArticleService.increment_view_count(article_id)

    assert cache.get(f'incite:article:{article_id}:views') == 1

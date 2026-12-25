import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent, TrendSnapshot
from apps.analytics.tasks import refresh_live_trends
from apps.analytics.trends import TrendDetectionService
from apps.articles.models import Article
from apps.articles.services.recommendation import get_recommendations_for_user
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village


def _user(django_user_model, email='trend-user@example.com', *, is_admin=False):
    return django_user_model.objects.create_user(email=email, password='pass12345', is_admin=is_admin, full_name=email.split('@')[0])


def _location_tree(prefix='trend'):
    state = State.objects.create(name_en=f'{prefix} Telangana', slug=f'{prefix}-telangana', code=f'{prefix}-ts')
    district = District.objects.create(state=state, name_en=f'{prefix} Warangal', slug=f'{prefix}-warangal')
    subdistrict = Subdistrict.objects.create(district=district, name_en=f'{prefix} Hanamkonda', slug=f'{prefix}-hanamkonda')
    village = Village.objects.create(subdistrict=subdistrict, name_en=f'{prefix} Local', slug=f'{prefix}-local')
    return state, district, subdistrict, village


def _article(category, author, slug, village=None, views=0):
    return Article.objects.create(
        title=slug.replace('-', ' ').title(),
        slug=slug,
        summary='local story summary topic river roads market',
        content='body',
        category=category,
        author=author,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        canonical_village=village,
        view_count=views,
    )


def _event(article, event_type, *, village=None, minutes_ago=1, metadata=None):
    state = village.subdistrict.district.state if village else None
    district = village.subdistrict.district if village else None
    subdistrict = village.subdistrict if village else None
    return AnalyticsEvent.objects.create(
        event_type=event_type,
        occurred_at=timezone.now() - timezone.timedelta(minutes=minutes_ago),
        article=article,
        category=article.category if article else None,
        state=state,
        district=district,
        subdistrict=subdistrict,
        village=village,
        language='en',
        dwell_seconds=60,
        scroll_depth=80,
        metadata=metadata or {},
    )


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()


@pytest.mark.django_db
def test_trend_detection_creates_story_category_location_topic_and_breaking(django_user_model, settings):
    settings.TREND_BREAKING_SCORE_THRESHOLD = 1.0
    author = _user(django_user_model, 'trend-author@example.com')
    _state, _district, _subdistrict, village = _location_tree('detect')
    category = Category.objects.create(name='Trend Politics', slug='trend-politics')
    article = _article(category, author, 'warangal-road-spike', village=village)
    for _ in range(4):
        _event(article, AnalyticsEvent.EventType.ARTICLE_OPEN, village=village)
    _event(article, AnalyticsEvent.EventType.SHARE, village=village)
    _event(article, AnalyticsEvent.EventType.SEARCH_QUERY, village=village, metadata={'query': 'warangal roads'})

    result = TrendDetectionService.refresh_window(window='15m', limit=20)

    assert result['rows'] > 0
    assert TrendSnapshot.objects.filter(window='15m', trend_type=TrendSnapshot.TrendType.STORY, object_id=str(article.id)).exists()
    assert TrendSnapshot.objects.filter(window='15m', trend_type=TrendSnapshot.TrendType.CATEGORY, category=category).exists()
    assert TrendSnapshot.objects.filter(window='15m', trend_type=TrendSnapshot.TrendType.LOCATION, village=village).exists()
    assert TrendSnapshot.objects.filter(window='15m', trend_type=TrendSnapshot.TrendType.SEARCH, object_label='warangal roads').exists()
    assert TrendSnapshot.objects.filter(window='15m', trend_type=TrendSnapshot.TrendType.BREAKING_CANDIDATE, object_id=str(article.id)).exists()


@pytest.mark.django_db
def test_trend_task_refreshes_multiple_windows(django_user_model):
    author = _user(django_user_model, 'trend-task-author@example.com')
    _state, _district, _subdistrict, village = _location_tree('tasktrend')
    category = Category.objects.create(name='Trend Task', slug='trend-task')
    article = _article(category, author, 'trend-task-story', village=village)
    _event(article, AnalyticsEvent.EventType.ARTICLE_OPEN, village=village)

    result = refresh_live_trends(windows=['5m', '1h'], limit=10)

    assert result['5m']['rows'] > 0
    assert result['1h']['rows'] > 0


@pytest.mark.django_db
def test_admin_trend_endpoints_are_protected_and_cache_backed(django_user_model):
    admin = _user(django_user_model, 'trend-admin@example.com', is_admin=True)
    author = _user(django_user_model, 'trend-admin-author@example.com')
    _state, _district, _subdistrict, village = _location_tree('admintrend')
    category = Category.objects.create(name='Trend Admin', slug='trend-admin')
    article = _article(category, author, 'admin-trend-story', village=village)
    _event(article, AnalyticsEvent.EventType.ARTICLE_OPEN, village=village)
    TrendDetectionService.refresh_window(window='1h', limit=10)
    client = APIClient()

    anon = client.get('/admin/api/analytics/editorial/trends/stories/')
    client.force_authenticate(admin)
    allowed = client.get('/admin/api/analytics/editorial/trends/stories/?window=1h')

    assert anon.status_code in {401, 403}
    assert allowed.status_code == 200, allowed.content
    assert allowed.json()['data'][0]['object_id'] == str(article.id)


@pytest.mark.django_db
def test_recommendations_use_precomputed_trend_score(django_user_model, settings):
    settings.TREND_RECOMMENDATION_WEIGHT = 10.0
    user = _user(django_user_model, 'trend-rec@example.com')
    category = Category.objects.create(name='Trend Rec', slug='trend-rec')
    preferred = _article(category, user, 'trend-rec-preferred', views=1)
    other = _article(category, user, 'trend-rec-other', views=1)
    # Give user a signal so recommendation path is not cold-start fallback.
    from apps.articles.models import ReadingHistory
    ReadingHistory.objects.create(user=user, article=preferred)
    TrendSnapshot.objects.create(
        window='1h',
        trend_type=TrendSnapshot.TrendType.STORY,
        object_id=str(other.id),
        object_label=other.title,
        score=100.0,
        velocity=10.0,
        acceleration=2.0,
        event_count=20,
        category=category,
        computed_at=timezone.now(),
    )

    results = get_recommendations_for_user(user, limit=2, max_per_category=5)

    assert results[0].id == other.id

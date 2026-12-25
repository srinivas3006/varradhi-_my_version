from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsAggregate, AnalyticsEvent
from apps.analytics.tasks import aggregate_analytics_events
from apps.articles.models import Article, RecommendationStats
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village
from apps.notifications.models import Notification


def _user(django_user_model, email='analytics-user@example.com', *, is_admin=False):
    return django_user_model.objects.create_user(
        email=email,
        password='pass12345',
        full_name=email.split('@')[0],
        is_admin=is_admin,
    )


def _location_tree(prefix='analytics'):
    state = State.objects.create(name_en=f'{prefix} Telangana', slug=f'{prefix}-telangana', code=f'{prefix}-ts')
    district = District.objects.create(state=state, name_en=f'{prefix} Suryapet', slug=f'{prefix}-suryapet')
    subdistrict = Subdistrict.objects.create(district=district, name_en=f'{prefix} Kodad', slug=f'{prefix}-kodad')
    village = Village.objects.create(subdistrict=subdistrict, name_en=f'{prefix} Mellacheruvu', slug=f'{prefix}-mellacheruvu')
    return state, district, subdistrict, village


def _article(category, village, slug='analytics-story'):
    return Article.objects.create(
        title='Analytics Story',
        slug=f'{slug}-{uuid4().hex[:6]}',
        summary='Analytics summary',
        content='Analytics content body',
        category=category,
        language='en',
        status=Article.StatusChoice.PUBLISHED,
        canonical_village=village,
    )


@pytest.mark.django_db
def test_analytics_event_ingestion_is_async_and_canonical(django_user_model):
    _state, district, _subdistrict, village = _location_tree('ingest')
    category = Category.objects.create(name='Politics', slug='analytics-politics')
    article = _article(category, village, 'canonical-ingest')
    user = _user(django_user_model)
    client = APIClient()
    client.force_authenticate(user)

    response = client.post(
        '/api/v1/analytics/events/',
        {'event_type': 'article_open', 'article_id': str(article.id), 'dwell_seconds': 12, 'scroll_depth': 80},
        format='json',
    )

    assert response.status_code == 202, response.content
    event = AnalyticsEvent.objects.get(article=article)
    assert event.user == user
    assert event.category == category
    assert event.district == district
    assert event.village == village
    assert event.dwell_seconds == 12
    assert event.scroll_depth == 80


@pytest.mark.django_db
def test_anonymous_analytics_event_requires_guest_or_session_id():
    client = APIClient()

    missing = client.post('/api/v1/analytics/events/', {'event_type': 'feed_refresh'}, format='json')
    accepted = client.post('/api/v1/analytics/events/', {'event_type': 'feed_refresh', 'guest_id': 'guest-1'}, format='json')

    assert missing.status_code == 400, missing.content
    assert accepted.status_code == 202, accepted.content
    event = AnalyticsEvent.objects.get(event_type=AnalyticsEvent.EventType.FEED_REFRESH)
    assert event.guest_hash
    assert event.guest_hash != 'guest-1'


@pytest.mark.django_db
def test_analytics_aggregation_groups_by_canonical_location():
    _state, district, _subdistrict, village = _location_tree('aggregate')
    category = Category.objects.create(name='Local', slug='analytics-local')
    article = _article(category, village, 'aggregate-story')
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=article.created_at,
        article=article,
        category=category,
        state=district.state,
        district=district,
        village=village,
        language='en',
        dwell_seconds=30,
    )

    updated = aggregate_analytics_events(period_type='day', hours=48)

    assert updated == 1
    aggregate = AnalyticsAggregate.objects.get(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)
    assert aggregate.district == district
    assert aggregate.village == village
    assert aggregate.category == category
    assert aggregate.event_count == 1
    assert aggregate.total_dwell_seconds == 30


@pytest.mark.django_db
def test_editorial_analytics_apis_are_admin_only(django_user_model):
    admin = _user(django_user_model, 'analytics-admin@example.com', is_admin=True)
    user = _user(django_user_model, 'analytics-normal@example.com')
    client = APIClient()

    anon = client.get('/admin/api/analytics/editorial/overview/')
    client.force_authenticate(user)
    forbidden = client.get('/admin/api/analytics/editorial/overview/')
    client.force_authenticate(admin)
    allowed = client.get('/admin/api/analytics/editorial/overview/')

    assert anon.status_code in {401, 403}
    assert forbidden.status_code == 403
    assert allowed.status_code == 200, allowed.content
    assert 'total_events' in allowed.json()['data']


@pytest.mark.django_db
def test_editorial_location_category_and_trending_dashboards(django_user_model):
    admin = _user(django_user_model, 'dash-admin@example.com', is_admin=True)
    _state, district, _subdistrict, village = _location_tree('dashboard')
    category = Category.objects.create(name='Sports', slug='analytics-sports')
    article = _article(category, village, 'trending-story')
    for event_type in [AnalyticsEvent.EventType.ARTICLE_IMPRESSION, AnalyticsEvent.EventType.ARTICLE_OPEN, AnalyticsEvent.EventType.SHARE]:
        AnalyticsEvent.objects.create(
            event_type=event_type,
            occurred_at=article.created_at,
            article=article,
            category=category,
            state=district.state,
            district=district,
            village=village,
            language='en',
        )
    client = APIClient()
    client.force_authenticate(admin)

    locations = client.get('/admin/api/analytics/editorial/locations/?level=district')
    categories = client.get('/admin/api/analytics/editorial/categories/')
    trending = client.get('/admin/api/analytics/editorial/trending-stories/')

    assert locations.status_code == 200, locations.content
    assert categories.status_code == 200, categories.content
    assert trending.status_code == 200, trending.content
    assert locations.json()['data'][0]['name'] == district.name_en
    assert categories.json()['data'][0]['name'] == category.name
    assert trending.json()['data'][0]['id'] == str(article.id)
    assert trending.json()['data'][0]['score'] > 0


@pytest.mark.django_db
def test_notification_search_and_recommendation_dashboards(django_user_model):
    from django.utils import timezone
    from apps.search.models import SearchLog

    admin = _user(django_user_model, 'misc-admin@example.com', is_admin=True)
    category = Category.objects.create(name='Business', slug='analytics-business')
    _state, _district, _subdistrict, village = _location_tree('misc')
    article = _article(category, village, 'recommendation-story')
    notification = Notification.objects.create(title='Alert', body='Body')
    AnalyticsEvent.objects.create(event_type=AnalyticsEvent.EventType.NOTIFICATION_DELIVERED, occurred_at=timezone.now(), notification=notification)
    AnalyticsEvent.objects.create(event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED, occurred_at=timezone.now(), notification=notification)
    SearchLog.objects.create(keyword='suryapet', result_count=1, language='en')
    RecommendationStats.objects.create(date=timezone.localdate(), article=article, impressions=10, clicks=2, dwell_seconds=120)
    client = APIClient()
    client.force_authenticate(admin)

    notifications = client.get('/admin/api/analytics/editorial/notifications/')
    search = client.get('/admin/api/analytics/editorial/search/')
    recommendations = client.get('/admin/api/analytics/editorial/recommendations/')
    feed = client.get('/admin/api/analytics/editorial/feed/')

    assert notifications.status_code == 200, notifications.content
    assert notifications.json()['data'][0]['ctr'] == 100.0
    assert search.status_code == 200, search.content
    assert search.json()['data']['total_queries'] == 1
    assert recommendations.status_code == 200, recommendations.content
    assert recommendations.json()['data']['ctr'] == 20.0
    assert feed.status_code == 200, feed.content

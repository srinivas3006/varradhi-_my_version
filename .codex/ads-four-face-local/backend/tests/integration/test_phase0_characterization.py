import pytest
import requests

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article, Blog, LiveNews, ReadingHistory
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


def _category(slug='phase0'):
    return Category.objects.create(name=slug.title(), slug=slug)


def _article(category, slug, **kwargs):
    defaults = {
        'title': slug.replace('-', ' ').title(),
        'slug': slug,
        'content': 'body text',
        'summary': 'summary text',
        'category': category,
        'status': Article.StatusChoice.PUBLISHED,
        'published_at': timezone.now(),
        'language': 'en',
    }
    defaults.update(kwargs)
    return Article.objects.create(**defaults)


@pytest.mark.django_db
def test_live_news_success_deactivates_stale_rows(monkeypatch, settings):
    stale = LiveNews.objects.create(
        youtube_video_id='phase0_stale',
        youtube_url='https://www.youtube.com/watch?v=phase0_stale',
        title='Old Live',
        channel_name='Old Channel',
        thumbnail_url='https://img.example/stale.jpg',
        description='old',
        is_active=True,
        sort_order=1,
    )
    settings.YOUTUBE_API_KEY = 'phase0-key'
    monkeypatch.setattr(
        'apps.articles.youtube_sources.YOUTUBE_CHANNELS',
        [{'name': 'Phase0 Channel', 'channel_id': 'phase0_channel'}],
    )

    def fake_get(url, params=None, timeout=None, **kwargs):
        params = params or {}
        if params.get('channelId') == 'phase0_channel':
            return FakeResp(json_data={'items': [{
                'id': {'videoId': 'phase0_live_vid'},
                'snippet': {
                    'title': 'LIVE Phase0 Bulletin',
                    'channelTitle': 'Phase0 Channel',
                    'description': 'live description',
                    'publishedAt': timezone.now().isoformat(),
                    'thumbnails': {'high': {'url': 'https://img.example/live.jpg'}},
                },
            }]})
        return FakeResp(json_data={'items': []})

    monkeypatch.setattr('apps.articles.http_client.get', fake_get)

    from apps.articles.tasks import fetch_live_news

    result = fetch_live_news()

    assert result['status'] == 'success'
    assert LiveNews.objects.filter(youtube_video_id='phase0_live_vid', is_active=True).exists()
    assert not LiveNews.objects.filter(id=stale.id).exists()


@pytest.mark.django_db
def test_feed_ranking_prioritizes_district_over_state():
    cat = _category('phase0-ranking')
    district = _article(cat, 'phase0-district', state='Telangana', district='Hyderabad')
    state = _article(cat, 'phase0-state', state='Telangana')
    national = _article(cat, 'phase0-national')

    rows = get_feed_scores([district.id, state.id, national.id], state='Telangana', district='Hyderabad')

    assert rows[district.id] > rows[state.id]
    assert rows[state.id] > rows[national.id]


@pytest.mark.django_db
def test_feed_ranking_uses_location_text_match_for_city_fallback():
    User = get_user_model()
    user = User.objects.create_user(email='phase0-city@example.com', password='pass')
    user.location_city = 'Hyderabad'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_city', 'location_state'])
    cat = _category('phase0-city')
    matched = _article(cat, 'phase0-hyderabad', title='Hyderabad local update')
    other = _article(cat, 'phase0-other-city', title='Remote city update')

    from apps.articles.selectors import get_feed_queryset

    scores = {
        row.id: float(row.feed_score)
        for row in get_feed_queryset(user=user, language='en').filter(id__in=[matched.id, other.id])
    }

    assert scores[matched.id] > scores[other.id]


@pytest.mark.django_db
def test_recommendation_ordering_prefers_read_category():
    cache.clear()
    User = get_user_model()
    user = User.objects.create_user(email='phase0-rec@example.com', password='pass')
    sports = _category('phase0-sports')
    politics = _category('phase0-politics')
    sports_article = _article(sports, 'phase0-sports-article', view_count=1)
    politics_article = _article(politics, 'phase0-politics-article', view_count=0)
    ReadingHistory.objects.create(user=user, article=sports_article)

    from apps.articles.services.recommendation import get_recommendations_for_user

    result = get_recommendations_for_user(user, limit=2, max_per_category=2)

    assert result
    assert result[0].category_id == sports.id
    assert politics_article in result


@pytest.mark.django_db
def test_feed_and_article_cache_invalidation_patterns():
    cache.clear()
    cat = _category('phase0-cache')
    article = _article(cat, 'phase0-cache-article')
    feed_key = 'feed:national:all:lang:en:cat:all:page:1:size:20'
    article_key = f'article:{article.id}:summary'
    cache.set(feed_key, {'ids': [str(article.id)]}, 300)
    cache.set(article_key, {'summary': 'old'}, 300)

    article.title = 'Phase0 Cache Article Updated'
    article.save(update_fields=['title', 'updated_at'])

    assert cache.get(feed_key) is None
    assert cache.get(article_key) is None


@pytest.mark.django_db
def test_scheduled_publish_publishes_due_articles_and_blogs():
    cat = _category('phase0-schedule')
    due = timezone.now() - timezone.timedelta(minutes=5)
    article = Article.objects.create(
        title='Phase0 Scheduled Article',
        slug='phase0-scheduled-article',
        content='scheduled article',
        category=cat,
        status=Article.StatusChoice.SCHEDULED,
        scheduled_at=due,
        language='en',
    )
    blog = Blog.objects.create(
        title='Phase0 Scheduled Blog',
        slug='phase0-scheduled-blog',
        content='scheduled blog',
        category=cat,
        is_published=False,
        scheduled_at=due,
    )

    from apps.articles.tasks import publish_scheduled_articles

    publish_scheduled_articles()

    article.refresh_from_db()
    blog.refresh_from_db()
    assert article.status == Article.StatusChoice.PUBLISHED
    assert article.published_at is not None
    assert article.scheduled_at is None
    assert blog.is_published is True
    assert blog.published_at is not None


@pytest.mark.django_db
def test_location_frontend_override_wins_when_backend_disagrees(monkeypatch):
    User = get_user_model()
    user = User.objects.create_user(email='phase0-location-front@example.com', password='pass')
    client = APIClient()
    client.force_authenticate(user=user)
    monkeypatch.setattr('apps.accounts.views.reverse_geocode', lambda lat, lon: {
        'city': 'Backend City',
        'district': 'Backend District',
        'state': 'Backend State',
        'country': 'India',
        'location_provider': 'nominatim',
    })

    response = client.post('/api/v1/user/location/', {
        'lat': 17.4,
        'lon': 78.4,
        'city': 'Frontend City',
        'district': 'Frontend District',
        'state': 'Frontend State',
        'country': 'India',
    }, format='json')

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.location_city == 'Frontend City'
    assert user.location_district == 'Frontend District'
    assert user.location_state == 'Frontend State'
    assert user.location_source == 'frontend'


@pytest.mark.django_db
def test_location_reverse_geocode_fallback_persists_hierarchy(monkeypatch):
    User = get_user_model()
    user = User.objects.create_user(email='phase0-location-back@example.com', password='pass')
    client = APIClient()
    client.force_authenticate(user=user)
    monkeypatch.setattr('apps.accounts.views.reverse_geocode', lambda lat, lon: {
        'village': 'Backend Village',
        'city': 'Backend City',
        'subdistrict': 'Backend Mandal',
        'district': 'Backend District',
        'state': 'Backend State',
        'country': 'India',
        'location_provider': 'nominatim',
    })

    response = client.post('/api/v1/user/location/', {'lat': 17.4, 'lon': 78.4}, format='json')

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.location_village == 'Backend Village'
    assert user.location_city == 'Backend City'
    assert user.location_subdistrict == 'Backend Mandal'
    assert user.location_district == 'Backend District'
    assert user.location_state == 'Backend State'
    assert user.location_source == 'nominatim'


def get_feed_scores(ids, **kwargs):
    from apps.articles.selectors import get_feed_queryset

    return {
        row.id: float(row.feed_score)
        for row in get_feed_queryset(user=None, language='en', **kwargs).filter(id__in=ids)
    }

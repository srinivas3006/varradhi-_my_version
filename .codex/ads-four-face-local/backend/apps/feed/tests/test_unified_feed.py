from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.analytics.models import UserPreference
from apps.articles.models import Article, LiveNews
from apps.categories.models import Category
from apps.feed.services.adapters import ArticleAdapter, LiveNewsAdapter, UGCAdapter
from apps.ugc.models import UGCUserProfile, UserNewsSubmission


@pytest.fixture
def category(db):
    return Category.objects.create(slug='feed-phase-d', name='Feed Phase D')


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        email='unified-feed@example.com',
        password='pass12345',
        full_name='Unified Feed User',
    )


@pytest.fixture
def auth_client(user):
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def _article(category, title='Article item', **overrides):
    slug = overrides.pop('slug', title.lower().replace(' ', '-'))
    return Article.objects.create(
        title=title,
        slug=slug,
        summary=f'{title} summary',
        content='content',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=overrides.pop('published_at', timezone.now()),
        language=overrides.pop('language', 'en'),
        state=overrides.pop('state', ''),
        district=overrides.pop('district', ''),
        priority_score=overrides.pop('priority_score', 0),
        is_breaking=overrides.pop('is_breaking', False),
        **overrides,
    )


def _ugc(user, title='UGC item', **overrides):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description=f'{title} description',
        language=overrides.pop('language', 'en'),
        content_type=UserNewsSubmission.ContentType.IMAGE,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://example.com/media.jpg',
        thumbnail_url='https://example.com/thumb.jpg',
        location_lat='17.385044',
        location_lon='78.486671',
        village=overrides.pop('village', ''),
        subdistrict=overrides.pop('subdistrict', ''),
        district=overrides.pop('district', ''),
        state=overrides.pop('state', ''),
        country='India',
        status=overrides.pop('status', UserNewsSubmission.Status.APPROVED),
        mobile_verified=True,
        **overrides,
    )


def _live(title='Live item', **overrides):
    video_id = overrides.pop('youtube_video_id', 'feedlive1')
    return LiveNews.objects.create(
        title=title,
        youtube_url=f'https://youtube.com/watch?v={video_id}',
        youtube_video_id=video_id,
        thumbnail_url='https://example.com/live.jpg',
        description='Live description',
        channel_name='Client News',
        language=overrides.pop('language', 'en'),
        is_active=True,
        **overrides,
    )


def _items(response):
    return response.json()['data']


@pytest.mark.django_db
def test_adapter_normalization(category, user):
    article = _article(category, title='Adapter Article', district='Suryapet', state='Telangana', priority_score=25)
    ugc = _ugc(user, title='Adapter UGC', village='Kesaram', district='Suryapet', state='Telangana')
    live = _live('Adapter Live')

    article_item = ArticleAdapter.adapt(article)
    ugc_item = UGCAdapter.adapt(ugc)
    live_item = LiveNewsAdapter.adapt(live)

    assert article_item['type'] == 'article'
    assert article_item['summary'] == 'Adapter Article summary'
    assert ugc_item['type'] == 'ugc'
    assert ugc_item['village'] == 'Kesaram'
    assert live_item['type'] == 'live'
    assert live_item['media_url'].endswith('feedlive1')


@pytest.mark.django_db
def test_mixed_source_aggregation(category, user):
    _article(category, title='Article visible', priority_score=10)
    _ugc(user, title='UGC visible')
    _live('Live visible')

    response = APIClient().get('/api/v1/feed/')

    assert response.status_code == 200, response.content
    types = {item['type'] for item in _items(response)}
    assert {'article', 'ugc', 'live'} <= types


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('include', 'expected_type'),
    [('articles', 'article'), ('ugc', 'ugc'), ('live', 'live')],
)
def test_source_filters(category, user, include, expected_type):
    _article(category, title='Filtered Article')
    _ugc(user, title='Filtered UGC')
    _live('Filtered Live')

    response = APIClient().get(f'/api/v1/feed/?include={include}')

    assert response.status_code == 200, response.content
    data = _items(response)
    assert data
    assert {item['type'] for item in data} == {expected_type}


@pytest.mark.django_db
def test_unified_feed_language_filters_every_source(category, user):
    _article(category, title='English Article', language='en')
    _ugc(user, title='Telugu UGC', language='te')
    _live('Telugu Live', language='te')

    english = APIClient().get('/api/v1/feed/?lang=en')
    telugu = APIClient().get('/api/v1/feed/?lang=te')
    all_languages = APIClient().get('/api/v1/feed/?lang=all')

    assert {item['title'] for item in _items(english)} == {'English Article'}
    assert {item['title'] for item in _items(telugu)} == {'Telugu UGC', 'Telugu Live'}
    assert {item['title'] for item in _items(all_languages)} == {
        'English Article',
        'Telugu UGC',
        'Telugu Live',
    }


@pytest.mark.django_db
def test_unified_feed_category_filters_articles_ugc_and_live(user):
    cache.clear()
    politics = Category.objects.create(slug='politics-category', name='Politics Category')
    health = Category.objects.create(slug='health-category', name='Health Category')
    _article(politics, title='Politics Article')
    _article(health, title='Health Article')
    _ugc(user, title='Politics UGC Slug', category=politics.slug)
    _ugc(user, title='Politics UGC Name', category=politics.name)
    _ugc(user, title='Health UGC', category=health.slug)
    _live('Uncategorized Live', youtube_video_id='categorylive1')

    response = APIClient().get(f'/api/v1/feed/?category={politics.slug}&lang=en')

    assert response.status_code == 200, response.content
    assert {item['title'] for item in _items(response)} == {
        'Politics Article',
        'Politics UGC Slug',
        'Politics UGC Name',
    }


@pytest.mark.django_db
def test_public_live_feed_uses_language_and_supports_all():
    _live('English Live', language='en', youtube_video_id='englishliv1')
    _live('Telugu Live', language='te', youtube_video_id='telugulive1')

    default_response = APIClient().get('/api/v1/articles/live/')
    telugu_response = APIClient().get('/api/v1/articles/live/?lang=te')
    all_response = APIClient().get('/api/v1/articles/live/?lang=all')

    assert [item['title'] for item in _items(default_response)] == ['English Live']
    assert [item['title'] for item in _items(telugu_response)] == ['Telugu Live']
    assert {item['title'] for item in _items(all_response)} == {
        'English Live',
        'Telugu Live',
    }


@pytest.mark.django_db
def test_main_feed_keeps_fresh_global_story_above_old_local_story(category):
    now = timezone.now()
    fresh = _article(category, title='Fresh Global', published_at=now)
    _article(
        category,
        title='Old Local',
        published_at=now - timedelta(days=10),
        state='Telangana',
        district='Hyderabad',
        priority_score=5000,
    )

    response = APIClient().get(
        '/api/v1/feed/?include=articles&scope=main&lang=en&state=Telangana&district=Hyderabad'
    )

    assert response.status_code == 200
    assert _items(response)[0]['id'] == str(fresh.id)


@pytest.mark.django_db
def test_main_feed_older_band_sorts_by_date_before_location(category):
    now = timezone.now()
    newest = _article(category, title='Newest Older Global', published_at=now - timedelta(days=4))
    _article(
        category,
        title='Older Local',
        published_at=now - timedelta(days=10),
        state='Telangana',
        district='Hyderabad',
        priority_score=5000,
    )

    response = APIClient().get(
        '/api/v1/feed/?include=articles&scope=main&lang=en&state=Telangana&district=Hyderabad'
    )

    assert response.status_code == 200
    assert _items(response)[0]['id'] == str(newest.id)


@pytest.mark.django_db
def test_location_ranking_prefers_village_match(auth_client, category, user):
    user.location_village = 'Kesaram'
    user.location_subdistrict = 'Mothey'
    user.location_district = 'Suryapet'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_village', 'location_subdistrict', 'location_district', 'location_state'])
    _article(category, title='State article', state='Telangana', priority_score=1)
    _ugc(user, title='Village UGC', village='Kesaram', subdistrict='Mothey', district='Suryapet', state='Telangana')

    response = auth_client.get('/api/v1/feed/')

    assert response.status_code == 200, response.content
    data = _items(response)
    assert data[0]['title'] == 'Village UGC'
    assert data[0]['priority_score'] > data[1]['priority_score']


@pytest.mark.django_db
def test_anonymous_feed(category, user):
    _article(category, title='Anonymous Article')

    response = APIClient().get('/api/v1/feed/')

    assert response.status_code == 200, response.content
    assert _items(response)[0]['title'] == 'Anonymous Article'


@pytest.mark.django_db
def test_authenticated_feed(category, user, auth_client):
    _article(category, title='Authenticated Article', state='Telangana')
    user.location_state = 'Telangana'
    user.save(update_fields=['location_state'])

    response = auth_client.get('/api/v1/feed/')

    assert response.status_code == 200, response.content
    assert _items(response)[0]['title'] == 'Authenticated Article'


@pytest.mark.django_db
def test_unified_feed_ugc_includes_public_uploader_name(user):
    _ugc(user, title='Citizen Update')

    response = APIClient().get('/api/v1/feed/?include=ugc')

    assert response.status_code == 200, response.content
    item = _items(response)[0]
    assert item['type'] == 'ugc'
    assert item['source'] == UserNewsSubmission.SourceType.USER_UPLOAD
    assert item['uploader']['display_name'] == 'Unified Feed User'
    assert item['uploader']['avatar_url'] is None


@pytest.mark.django_db
def test_unified_feed_ugc_uploader_falls_back_to_email_prefix():
    user = get_user_model().objects.create_user(
        email='ganaganiganesh884@gmail.com',
        password='pass12345',
        full_name='',
    )
    _ugc(user, title='Citizen Email Fallback')

    response = APIClient().get('/api/v1/feed/?include=ugc')

    assert response.status_code == 200, response.content
    display_name = _items(response)[0]['uploader']['display_name']
    assert display_name == 'ganaganiganesh884'
    assert '@' not in display_name


@pytest.mark.django_db
def test_unified_feed_ugc_uploader_includes_profile_photo_url(user):
    user.profile_image = 'profiles/unified-reporter.jpg'
    user.save(update_fields=['profile_image'])
    _ugc(user, title='Citizen Avatar')

    response = APIClient().get('/api/v1/feed/?include=ugc')

    assert response.status_code == 200, response.content
    avatar_url = _items(response)[0]['uploader']['avatar_url']
    assert avatar_url
    assert avatar_url.endswith('/profiles/unified-reporter.jpg')


@pytest.mark.django_db
def test_unified_feed_uses_category_preference_for_authenticated_user(user, auth_client):
    cache.clear()
    sports = Category.objects.create(slug='sports-unified', name='Sports Unified')
    politics = Category.objects.create(slug='politics-unified', name='Politics Unified')
    preferred = _article(
        sports,
        title='Preferred Unified Sports',
        priority_score=0,
        published_at=timezone.now() - timedelta(hours=1),
    )
    _article(
        politics,
        title='Fresh Unified Politics',
        priority_score=0,
        published_at=timezone.now(),
    )
    UserPreference.objects.create(user=user, category_weights={'sports-unified': 10.0})

    response = auth_client.get('/api/v1/feed/?include=articles')

    assert response.status_code == 200, response.content
    assert _items(response)[0]['id'] == str(preferred.id)


@pytest.mark.django_db
def test_pagination_compatibility(category):
    _article(category, title='Newest Article', published_at=timezone.now())
    _article(category, title='Older Article', published_at=timezone.now() - timedelta(hours=2))

    response = APIClient().get('/api/v1/feed/?page_size=1')

    assert response.status_code == 200, response.content
    body = response.json()
    assert len(body['data']) == 1
    assert body['meta']['next']
    assert 'previous' in body['meta']


@pytest.mark.django_db
def test_blocked_ugc_excluded_from_unified_feed(user):
    _ugc(user, title='Blocked UGC')
    UGCUserProfile.objects.create(user=user, is_blocked_uploader=True)

    response = APIClient().get('/api/v1/feed/?include=ugc')

    assert response.status_code == 200, response.content
    assert _items(response) == []


@pytest.mark.django_db
def test_unified_feed_local_scope_excludes_unrelated_ugc(user):
    _ugc(user, title='Suryapet UGC', district='Suryapet', state='Telangana')
    _ugc(user, title='Hyderabad UGC', district='Hyderabad', state='Telangana')

    response = APIClient().get('/api/v1/feed/?include=ugc&scope=local&state=Telangana&district=Suryapet')

    assert response.status_code == 200, response.content
    assert [item['title'] for item in _items(response)] == ['Suryapet UGC']


@pytest.mark.django_db
def test_unified_feed_local_scope_uses_authenticated_profile_location(auth_client, user):
    user.location_district = 'Suryapet'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_district', 'location_state'])
    _ugc(user, title='Suryapet UGC', district='Suryapet', state='Telangana')
    _ugc(user, title='Hyderabad UGC', district='Hyderabad', state='Telangana')

    response = auth_client.get('/api/v1/feed/?include=ugc&scope=local')

    assert response.status_code == 200, response.content
    assert [item['title'] for item in _items(response)] == ['Suryapet UGC']

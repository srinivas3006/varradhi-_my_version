import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ads.models import AdBanner
from apps.articles import feed_cache
from apps.articles.models import Article, LiveNews, NewsVideo, RecommendationStats
from apps.bookmarks.models import Bookmark
from apps.categories.models import Category
from apps.cms.models import CMSPage
from apps.polls.models import Poll
from apps.quotes.models import Quote
from apps.ugc.models import UserNewsSubmission


@pytest.fixture
def category(db):
    return Category.objects.create(name='Local', slug='local')


@pytest.fixture
def other_category(db):
    return Category.objects.create(name='Sports', slug='sports')


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        email='guest-permissions@example.com',
        password='pass12345',
        full_name='Guest Permissions',
    )


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='guest-admin@example.com',
        password='pass12345',
        full_name='Guest Admin',
        is_admin=True,
        is_staff=True,
    )


def _article(category, title, **overrides):
    return Article.objects.create(
        title=title,
        slug=overrides.pop('slug', title.lower().replace(' ', '-')),
        summary=overrides.pop('summary', f'{title} summary'),
        content=overrides.pop('content', f'{title} body'),
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=overrides.pop('published_at', timezone.now()),
        language=overrides.pop('language', 'en'),
        **overrides,
    )


def _ugc(user, title, **location):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description=f'{title} description',
        language=location.get('language', 'en'),
        content_type=UserNewsSubmission.ContentType.IMAGE,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://example.com/media.jpg',
        thumbnail_url='https://example.com/thumb.jpg',
        location_lat='17.385044',
        location_lon='78.486671',
        village=location.get('village', ''),
        subdistrict=location.get('subdistrict', ''),
        district=location.get('district', ''),
        state=location.get('state', ''),
        country='India',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
    )


def _data(response):
    return response.json()['data']


@pytest.mark.django_db
def test_guest_public_content_endpoints(category, user):
    cache.clear()
    article = _article(category, 'Public Article', is_featured=True)
    LiveNews.objects.create(
        title='Live Public',
        youtube_url='https://youtube.com/watch?v=publiclive1',
        youtube_video_id='publiclive1',
        is_active=True,
    )
    NewsVideo.objects.create(
        title='Video Public',
        youtube_video_id='publicvid1',
        youtube_url='https://youtube.com/watch?v=publicvid1',
        published_at=timezone.now(),
        is_short=False,
    )
    NewsVideo.objects.create(
        title='Short Public',
        youtube_video_id='publicshort1',
        youtube_url='https://youtube.com/watch?v=publicshort1',
        published_at=timezone.now(),
        is_short=True,
        language='te',
    )
    _ugc(user, 'UGC Public')
    Poll.objects.create(question='Poll?', option_a='A', option_b='B', is_active=True)
    AdBanner.objects.create(title='Feed Ad', image_url='https://example.com/ad.jpg', is_active=True)
    CMSPage.objects.create(title='About', slug='about', content='About VARADHI', is_active=True)
    Quote.objects.create(text='Local news matters.', is_active=True)

    client = APIClient()
    endpoints = [
        '/api/v1/articles/feed/',
        f'/api/v1/articles/{article.slug}/',
        '/api/v1/articles/featured/',
        '/api/v1/categories/',
        '/api/v1/search/?q=Public',
        '/api/v1/feed/',
        '/api/v1/articles/live/',
        '/api/v1/articles/video-feed/',
        '/api/v1/articles/shorts-feed/',
        '/api/v1/ugc/feed/',
        '/api/v1/polls/',
        '/api/v1/ads/',
        '/api/v1/cms/about/',
        '/api/v1/quotes/random/',
        '/api/v1/articles/recommendations/',
    ]

    for endpoint in endpoints:
        response = client.get(endpoint)
        assert response.status_code == 200, endpoint


@pytest.mark.django_db
def test_guest_article_feed_location_language_category_and_cache(category, other_category):
    cache.clear()
    state_article = _article(
        category,
        'Telangana Story',
        state='Telangana',
        coverage_level=Article.CoverageLevel.STATE,
    )
    remote_article = _article(
        category,
        'Andhra Story',
        state='Andhra Pradesh',
        coverage_level=Article.CoverageLevel.STATE,
    )
    district_article = _article(
        category,
        'Hyderabad Story',
        state='Telangana',
        district='Hyderabad',
        coverage_level=Article.CoverageLevel.DISTRICT,
    )
    city_article = _article(
        category,
        'Hyderabad city update',
        state='Telangana',
        district='Hyderabad',
        metadata={'city': 'Hyderabad'},
        coverage_level=Article.CoverageLevel.LOCAL,
    )
    village_article = _article(
        category,
        'Kesaram village update',
        state='Telangana',
        district='Suryapet',
        metadata={'village': 'Kesaram'},
        location_tags=['Kesaram'],
        coverage_level=Article.CoverageLevel.LOCAL,
    )
    subdistrict_article = _article(
        category,
        'Mothey mandal update',
        state='Telangana',
        district='Suryapet',
        metadata={'subdistrict': 'Mothey'},
        coverage_level=Article.CoverageLevel.LOCAL,
    )
    _article(other_category, 'Other Category Story')
    telugu_article = _article(category, 'Telugu Local', language='te')

    client = APIClient()

    state_resp = client.get('/api/v1/articles/feed/', {'state': 'Telangana'})
    assert state_resp.status_code == 200
    state_slugs = [item['slug'] for item in _data(state_resp)]
    assert state_article.slug in state_slugs
    assert remote_article.slug not in state_slugs

    district_resp = client.get('/api/v1/articles/feed/', {'state': 'Telangana', 'district': 'Hyderabad'})
    assert district_resp.status_code == 200
    district_slugs = [item['slug'] for item in _data(district_resp)]
    assert district_slugs.index(district_article.slug) < district_slugs.index(state_article.slug)

    city_resp = client.get('/api/v1/articles/feed/', {'state': 'Telangana', 'city': 'Hyderabad'})
    assert city_resp.status_code == 200
    city_slugs = {item['slug'] for item in _data(city_resp)}
    assert {district_article.slug, city_article.slug} <= city_slugs
    assert remote_article.slug not in city_slugs

    village_resp = client.get('/api/v1/articles/feed/', {'state': 'Telangana', 'village': 'Kesaram'})
    assert village_resp.status_code == 200
    village_slugs = {item['slug'] for item in _data(village_resp)}
    assert village_article.slug in village_slugs
    assert remote_article.slug not in village_slugs

    subdistrict_resp = client.get('/api/v1/articles/feed/', {'state': 'Telangana', 'subdistrict': 'Mothey'})
    assert subdistrict_resp.status_code == 200
    subdistrict_slugs = {item['slug'] for item in _data(subdistrict_resp)}
    assert subdistrict_article.slug in subdistrict_slugs
    assert remote_article.slug not in subdistrict_slugs

    lang_resp = client.get('/api/v1/articles/feed/', {'lang': 'te'})
    assert lang_resp.status_code == 200
    assert [item['slug'] for item in _data(lang_resp)] == [telugu_article.slug]

    category_resp = client.get('/api/v1/articles/feed/', {'category': other_category.slug})
    assert category_resp.status_code == 200
    assert {item['slug'] for item in _data(category_resp)} == {'other-category-story'}

    assert feed_cache.make_cache_key(state='Telangana', village='Kesaram') != feed_cache.make_cache_key(
        state='Telangana',
        village='OtherVillage',
    )
    assert feed_cache.make_cache_key(state='Telangana', subdistrict='Mothey') != feed_cache.make_cache_key(
        state='Telangana',
        subdistrict='OtherMandal',
    )


@pytest.mark.django_db
def test_guest_article_feed_without_lang_defaults_to_english(category):
    cache.clear()
    english = _article(category, 'English Feed Story', language='en')
    telugu = _article(category, 'Telugu Feed Story', language='te')

    response = APIClient().get('/api/v1/articles/feed/')

    assert response.status_code == 200
    slugs = {item['slug'] for item in _data(response)}
    assert slugs == {english.slug}


@pytest.mark.django_db
def test_guest_unified_and_ugc_feed_respect_location(category, user):
    cache.clear()
    _article(category, 'Remote Article', state='Andhra Pradesh', district='Vizag')
    local_article = _article(category, 'Kesaram Article', state='Telangana', district='Suryapet', location_tags=['Kesaram'])
    _ugc(user, 'Remote UGC', state='Andhra Pradesh', district='Vizag')
    local_ugc = _ugc(
        user,
        'Kesaram UGC',
        state='Telangana',
        district='Suryapet',
        subdistrict='Mothey',
        village='Kesaram',
    )
    client = APIClient()

    unified = client.get(
        '/api/v1/feed/',
        {'include': 'articles', 'state': 'Telangana', 'district': 'Suryapet', 'village': 'Kesaram'},
    )
    assert unified.status_code == 200
    assert _data(unified)[0]['id'] == str(local_article.id)

    ugc = client.get(
        '/api/v1/ugc/feed/',
        {'state': 'Telangana', 'district': 'Suryapet', 'subdistrict': 'Mothey', 'village': 'Kesaram'},
    )
    assert ugc.status_code == 200
    assert _data(ugc)[0]['id'] == str(local_ugc.id)


@pytest.mark.django_db
def test_guest_and_logged_in_recommendations(category, user):
    cache.clear()
    article = _article(category, 'Recommended Story', state='Telangana', district='Hyderabad')
    Bookmark.objects.create(user=user, article=article)

    guest = APIClient().get('/api/v1/articles/recommendations/', {'state': 'Telangana', 'district': 'Hyderabad'})
    assert guest.status_code == 200
    assert isinstance(_data(guest), list)
    assert _data(guest)[0]['is_bookmarked'] is False
    assert _data(guest)[0]['share_url'].endswith('/article/recommended-story/')

    client = APIClient()
    client.force_authenticate(user=user)
    logged_in = client.get('/api/v1/articles/recommendations/')
    assert logged_in.status_code == 200
    assert _data(logged_in)[0]['is_bookmarked'] is True


@pytest.mark.django_db
def test_protected_actions_remain_login_required(category, user):
    article = _article(category, 'Bookmark Protected')
    bookmark = Bookmark.objects.create(user=user, article=article)
    guest = APIClient()

    for method, endpoint, payload in [
        ('post', '/api/v1/ugc/submit/', {}),
        ('post', '/api/v1/ugc/upload-media/', {}),
        ('get', '/api/v1/bookmarks/', None),
        ('post', '/api/v1/bookmarks/', {'article_id': str(article.id)}),
        ('post', '/api/v1/bookmarks/toggle/', {'article_id': str(article.id)}),
        ('delete', f'/api/v1/bookmarks/{bookmark.id}/', None),
        ('get', '/api/v1/auth/me/', None),
        ('patch', '/api/v1/auth/me/', {'full_name': 'Nope'}),
        ('post', '/api/v1/user/location/', {'state': 'Telangana'}),
        ('patch', '/api/v1/users/me/preferences/', {'category_weights': {'local': 1.0}}),
        ('get', '/api/v1/notifications/inbox/', None),
    ]:
        response = getattr(guest, method)(endpoint, payload or {}, format='json')
        assert response.status_code in {401, 403}, endpoint

    client = APIClient()
    client.force_authenticate(user=user)
    assert client.post('/api/v1/ugc/submit/', {}, format='json').status_code == 400
    assert client.post('/api/v1/ugc/upload-media/', {}, format='json').status_code == 400
    assert client.get('/api/v1/bookmarks/').status_code == 200
    assert client.post('/api/v1/bookmarks/toggle/', {'article_id': str(article.id)}, format='json').status_code in {200, 201}


@pytest.mark.django_db
def test_internal_stats_are_admin_only(category, user, admin_user):
    article = _article(category, 'Metrics Story')
    RecommendationStats.objects.create(date=timezone.localdate(), article=article, impressions=1, clicks=1)
    endpoints = [
        '/api/v1/articles/recommendation-metrics/?top=1',
        '/api/v1/articles/tts/stats/',
    ]
    guest = APIClient()
    regular = APIClient()
    regular.force_authenticate(user=user)
    admin = APIClient()
    admin.force_authenticate(user=admin_user)

    for endpoint in endpoints:
        assert guest.get(endpoint).status_code in {401, 403}
        assert regular.get(endpoint).status_code == 403
        assert admin.get(endpoint).status_code == 200

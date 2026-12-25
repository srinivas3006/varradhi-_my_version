from datetime import timedelta

import pytest
from django.core.cache import cache
from django.core.checks import run_checks
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article
from apps.categories.models import Category
from apps.search.models import SearchLog
from apps.search.services import SearchService
from apps.locations.models import District, State, Subdistrict, Village
from apps.polls.models import Poll
from apps.posters.models import Poster
from apps.quotes.models import Quote
from apps.search.tasks import anonymize_old_search_logs, log_search_query
from apps.ugc.models import UGCUserProfile, UserNewsSubmission


@pytest.fixture
def category(db):
    return Category.objects.create(slug='sports', name='Sports')


@pytest.fixture
def politics_category(db):
    return Category.objects.create(slug='politics', name='Politics')


@pytest.fixture
def admin_user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='search-admin@example.com',
        password='pass12345',
        full_name='Search Admin',
        is_admin=True,
    )




def _search_location_tree(prefix='search'):
    state = State.objects.create(name_en='Telangana', slug=f'telangana-{prefix}', code=f'TS-{prefix}')
    district = District.objects.create(state=state, name_en='Suryapet', slug=f'suryapet-{prefix}', code=f'SP-{prefix}')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', slug=f'mothey-{prefix}', code=f'MT-{prefix}')
    village = Village.objects.create(subdistrict=subdistrict, name_en='Kesaram', slug=f'kesaram-{prefix}', lgd_village_code=f'VG-{prefix}')
    return state, district, subdistrict, village


def _article(category, title, *, language='en', slug=None):
    return Article.objects.create(
        title=title,
        slug=slug or title.lower().replace(' ', '-'),
        summary=f'{title} summary',
        content=f'{title} content body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        language=language,
        published_at=timezone.now(),
        source_name='VARADHI News',
    )


@pytest.mark.django_db
def test_search_endpoint_success_uses_fallback_in_sqlite(category):
    cache.clear()
    _article(category, 'Cricket Final Live')

    response = APIClient().get('/api/v1/search/?q=cricket&lang=en')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['keyword'] == 'cricket'
    assert data['result_count'] == 1
    assert len(data['results']) == 1
    assert data['results'][0]['title'] == 'Cricket Final Live'


@pytest.mark.django_db
def test_search_endpoint_empty_query_validation():
    response = APIClient().get('/api/v1/search/?q=')

    assert response.status_code == 400
    assert response.json()['errors']['details']['q'] == 'Search keyword is required.'


@pytest.mark.django_db
def test_search_language_and_category_filters(category, politics_category):
    cache.clear()
    _article(category, 'Cricket Telugu', language='te', slug='cricket-telugu')
    _article(politics_category, 'Cricket Politics', language='en', slug='cricket-politics')
    _article(category, 'Cricket English Sports', language='en', slug='cricket-english-sports')

    response = APIClient().get('/api/v1/search/?q=cricket&lang=en&category=sports')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['keyword'] == 'cricket'
    assert data['result_count'] == 1
    assert len(data['results']) == 1
    assert data['results'][0]['slug'] == 'cricket-english-sports'


@pytest.mark.django_db
def test_search_returns_public_universal_sections_without_breaking_articles(category, django_user_model):
    cache.clear()
    article = _article(category, 'Suryapet Development', language='te', slug='suryapet-development')
    reporter = django_user_model.objects.create_user(
        email='universal-search@example.com',
        password='pass12345',
    )
    UGCUserProfile.objects.create(user=reporter)
    approved_ugc = UserNewsSubmission.objects.create(
        user=reporter,
        mobile='9876543210',
        title='Suryapet Citizen Report',
        description='Local development update',
        content_type=UserNewsSubmission.ContentType.TEXT,
        language='te',
        status=UserNewsSubmission.Status.APPROVED,
        media_metadata={'publication_level': 'global'},
        location_lat=17.1,
        location_lon=79.6,
    )
    UserNewsSubmission.objects.create(
        user=reporter,
        mobile='9876543210',
        title='Suryapet Rejected Report',
        description='This must remain private',
        content_type=UserNewsSubmission.ContentType.TEXT,
        language='te',
        status=UserNewsSubmission.Status.REJECTED,
        media_metadata={'publication_level': 'global'},
        location_lat=17.1,
        location_lon=79.6,
    )
    poster = Poster.objects.create(
        title='Suryapet Festival Poster',
        category='festival',
        image_url='https://example.com/poster.jpg',
        language='te',
        is_active=True,
    )
    poll = Poll.objects.create(
        question='What should Suryapet improve?',
        option_a='Roads',
        option_b='Parks',
        is_active=True,
    )
    quote = Quote.objects.create(text='Suryapet grows together', author='VARADHI', is_active=True)

    response = APIClient().get('/api/v1/search/', {'q': 'Suryapet', 'lang': 'te'})

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['results'][0]['id'] == str(article.id)
    assert data['sections']['articles'] == data['results']
    assert data['sections']['ugc'][0]['id'] == str(approved_ugc.id)
    assert data['sections']['posters'][0]['id'] == str(poster.id)
    assert data['sections']['polls'][0]['id'] == str(poll.id)
    assert data['sections']['quotes'][0]['id'] == str(quote.id)
    assert data['counts']['articles'] == 1
    assert data['counts']['ugc'] == 1
    assert data['universal_result_count'] >= 5


@pytest.mark.django_db
def test_zero_result_search_returns_suggestions_and_filters():
    cache.clear()
    SearchLog.objects.create(keyword='suryapet politics', result_count=3, language='en')

    response = APIClient().get('/api/v1/search/?q=suryapetzzz&lang=en')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['result_count'] == 0
    assert data['filters']['language'] == 'en'
    assert isinstance(data['suggestions'], list)
    assert data['cache_ttl_seconds'] >= 1


@pytest.mark.django_db
def test_search_matches_canonical_location_without_legacy_text(category):
    cache.clear()
    _, _, _, village = _search_location_tree('canonical-search')
    Article.objects.create(
        title='Road work update',
        slug='road-work-canonical-search',
        summary='Generic local update',
        content='No location name in body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        language='en',
        published_at=timezone.now(),
        source_name='VARADHI News',
        state='',
        district='',
        metadata={},
        location_tags=[],
        canonical_village=village,
    )

    response = APIClient().get('/api/v1/search/?q=Kesaram&lang=en')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['result_count'] == 1
    assert data['results'][0]['slug'] == 'road-work-canonical-search'


@pytest.mark.django_db
def test_search_matches_legacy_location_fields(category):
    cache.clear()
    article = _article(category, 'Road repairs update', slug='legacy-location-search')
    article.state = 'Telangana'
    article.district = 'Vikarabad'
    article.metadata = {'subdistrict': 'Mominpet', 'village': 'Velchal'}
    article.save(update_fields=['state', 'district', 'metadata', 'updated_at'])

    response = APIClient().get('/api/v1/search/', {'q': 'Velchal', 'lang': 'en'})

    assert response.status_code == 200, response.content
    assert response.json()['data']['results'][0]['id'] == str(article.id)


@pytest.mark.django_db
def test_search_without_language_searches_all_languages(category):
    cache.clear()
    article = _article(
        category,
        'తెలంగాణ గ్రామీణ రహదారుల అభివృద్ధి',
        language='te',
        slug='telugu-search-without-language',
    )

    response = APIClient().get('/api/v1/search/', {'q': 'గ్రామీణ రహదారుల'})

    assert response.status_code == 200, response.content
    assert response.json()['data']['results'][0]['id'] == str(article.id)
    assert response.json()['data']['filters']['language'] == 'all'


@pytest.mark.django_db
def test_search_article_pagination(category):
    cache.clear()
    for index in range(3):
        _article(category, f'Water project update {index}', slug=f'water-project-{index}')

    response = APIClient().get('/api/v1/search/', {
        'q': 'Water project',
        'lang': 'en',
        'page': 2,
        'page_size': 1,
    })

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert len(data['results']) == 1
    assert data['pagination'] == {
        'page': 2,
        'page_size': 1,
        'total_results': 3,
        'total_pages': 3,
        'has_next': True,
        'has_previous': True,
    }


@pytest.mark.django_db
def test_article_save_invalidates_search_cache(category):
    cache.clear()
    before = SearchService.make_cache_key('breaking', 'en')
    _article(category, 'Breaking district update')
    after = SearchService.make_cache_key('breaking', 'en')

    assert before != after


@pytest.mark.django_db
def test_search_cache_hit_behavior(monkeypatch, category):
    cache.clear()
    article = _article(category, 'Cached Cricket Story')
    cache_key = SearchService.make_cache_key('cricket', 'en', None)
    cache.set(cache_key, {'ids': [article.id], 'result_count': 1}, 300)
    events = []
    monkeypatch.setattr('apps.search.services.structured_log', lambda level, message, **data: events.append(message))

    qs, count = SearchService.search_articles('cricket', language='en')

    assert count == 1
    assert list(qs)[0].id == article.id
    assert 'search_cache_hit' in events


@pytest.mark.django_db
def test_search_log_creation_task(django_user_model):
    user = django_user_model.objects.create_user(email='search-user@example.com', password='pass12345')

    log_search_query(keyword='budget', result_count=3, language='en', user_id=str(user.id))

    log = SearchLog.objects.get(keyword='budget')
    assert log.result_count == 3
    assert log.user == user


@pytest.mark.django_db
def test_trending_endpoint_public_success(admin_user):
    SearchLog.objects.create(keyword='cricket', result_count=2, language='en')
    SearchLog.objects.create(keyword='cricket', result_count=1, language='en')
    client = APIClient()

    response = client.get('/api/v1/search/trending/?days=7')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['keyword'] == 'cricket'
    assert data[0]['search_count'] == 2


@pytest.mark.django_db
def test_zero_result_endpoint_public_success(admin_user):
    SearchLog.objects.create(keyword='missing topic', result_count=0, language='en')
    client = APIClient()

    response = client.get('/api/v1/search/zero-results/?days=7')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['keyword'] == 'missing topic'
    assert data[0]['search_count'] == 1


@pytest.mark.django_db
def test_anonymization_task_clears_old_user(django_user_model):
    user = django_user_model.objects.create_user(email='old-search@example.com', password='pass12345')
    log = SearchLog.objects.create(keyword='old query', result_count=1, language='en', user=user)
    SearchLog.objects.filter(id=log.id).update(created_at=timezone.now() - timedelta(days=91))

    updated = anonymize_old_search_logs()

    log.refresh_from_db()
    assert updated == 1
    assert log.user is None
    assert log.is_anonymized is True


@override_settings(
    DEBUG=False,
    ENVIRONMENT='production',
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=False,
    MEDIA_PROVIDER='s3',
    AWS_STORAGE_BUCKET_NAME='incite-media',
    STORAGES={
        'default': {'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    },
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
    CELERY_BROKER_URL='redis://redis:6379/1',
    CELERY_RESULT_BACKEND='redis://redis:6379/2',
    DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
)
def test_search_deployment_check_warns_for_non_postgres():
    messages = run_checks()

    assert 'incite.W006' in {message.id for message in messages}

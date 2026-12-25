import pytest
from django.urls import reverse
from django.core.cache import cache
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.utils import timezone

from apps.articles.models import Article
from apps.locations.models import District, State, Subdistrict, Village


def _location_tree(prefix='feed'):
    state = State.objects.create(name_en='Telangana', slug=f'telangana-{prefix}', code=f'TS-{prefix}'[:20])
    district = District.objects.create(
        state=state,
        name_en='Suryapet',
        slug=f'suryapet-{prefix}',
        code=f'SP-{prefix}'[:20],
    )
    subdistrict = Subdistrict.objects.create(
        district=district,
        name_en='Mothey',
        slug=f'mothey-{prefix}',
        code=f'MT-{prefix}'[:20],
    )
    village = Village.objects.create(
        subdistrict=subdistrict,
        name_en='Kesaram',
        slug=f'kesaram-{prefix}',
        lgd_village_code=f'VG-{prefix}'[:20],
    )
    return state, district, subdistrict, village


@pytest.mark.django_db
def test_feed_ordering_and_pagination(api_client, default_category):
    cache.clear()
    now = timezone.now()
    latest = Article.objects.create(title='Latest News', slug='latest-news', content='x', category=default_category, status=Article.StatusChoice.PUBLISHED, published_at=now, language='en', state='', district='', priority_score=50.0)
    middle = Article.objects.create(title='Middle News', slug='middle-news', content='x', category=default_category, status=Article.StatusChoice.PUBLISHED, published_at=now - timezone.timedelta(minutes=10), language='en', state='Andhra Pradesh', district='', priority_score=120.0)
    older = Article.objects.create(title='Older High Priority News', slug='older-high-priority-news', content='x', category=default_category, status=Article.StatusChoice.PUBLISHED, published_at=now - timezone.timedelta(hours=1), language='en', state='Telangana', district='Hyderabad', priority_score=2000.0)

    url = '/api/v1/articles/feed/'
    resp = api_client.get(url, {'lang': 'en', 'state': 'Telangana', 'district': 'Hyderabad', 'page': 1, 'page_size': 10})
    assert resp.status_code == 200
    data = resp.json()
    payload = data.get('data') or data
    results = payload.get('results') if isinstance(payload, dict) else payload
    slugs = [r.get('slug') for r in results]
    assert slugs[:2] == [latest.slug, older.slug]
    assert middle.slug not in slugs

    # Test pagination DB query reduction on cache hit
    cache.clear()
    # first request populates cache
    resp1 = api_client.get(url, {'lang': 'en', 'state': 'Telangana', 'district': 'Hyderabad', 'page': 1, 'page_size': 2})
    assert resp1.status_code == 200
    # second request should hit cache -> zero DB queries
    with CaptureQueriesContext(connection) as ctx:
        resp2 = api_client.get(url, {'lang': 'en', 'state': 'Telangana', 'district': 'Hyderabad', 'page': 1, 'page_size': 2})
    assert resp2.status_code == 200
    assert len(ctx) == 0


@pytest.mark.django_db
def test_main_feed_freshness_precedes_old_location_boost(api_client, default_category):
    cache.clear()
    now = timezone.now()
    fresh = Article.objects.create(
        title='Fresh National',
        slug='fresh-national',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now,
        language='en',
        priority_score=0,
    )
    Article.objects.create(
        title='Old Hyderabad',
        slug='old-hyderabad',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now - timezone.timedelta(days=10),
        language='en',
        state='Telangana',
        district='Hyderabad',
        priority_score=5000,
    )

    response = api_client.get(
        '/api/v1/articles/feed/',
        {'lang': 'en', 'scope': 'main', 'state': 'Telangana', 'district': 'Hyderabad'},
    )

    assert response.status_code == 200
    assert response.json()['data'][0]['id'] == str(fresh.id)


@pytest.mark.django_db
def test_feed_returns_frontend_fields_and_breaking_filter(api_client, default_category):
    cache.clear()
    breaking = Article.objects.create(
        title='Breaking Local',
        slug='breaking-local',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        is_breaking=True,
        coverage_level=Article.CoverageLevel.GLOBAL,
        location_tags=['Kesaram', 'Hyderabad', 'Telangana'],
        metadata={'subdistrict': 'Mothey'},
    )
    Article.objects.create(
        title='Normal Local',
        slug='normal-local',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        is_breaking=False,
    )

    resp = api_client.get('/api/v1/articles/feed/', {'lang': 'en', 'breaking': 'true'})

    assert resp.status_code == 200
    payload = resp.json()['data']
    results = payload.get('results') if isinstance(payload, dict) else payload
    assert [item['slug'] for item in results] == [breaking.slug]
    item = results[0]
    assert item['is_bookmarked'] is False
    assert item['share_url'].endswith('/article/breaking-local/')
    assert item['village'] == 'Kesaram'
    assert item['subdistrict'] == 'Mothey'


@pytest.mark.django_db
def test_feed_uses_created_at_as_tie_breaker(api_client, default_category):
    cache.clear()
    published = timezone.now()
    older_created = Article.objects.create(
        title='Older Created',
        slug='older-created',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=published,
        language='en',
    )
    newer_created = Article.objects.create(
        title='Newer Created',
        slug='newer-created',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=published,
        language='en',
    )
    Article.objects.filter(id=older_created.id).update(created_at=published - timezone.timedelta(minutes=10))
    Article.objects.filter(id=newer_created.id).update(created_at=published)

    response = api_client.get('/api/v1/articles/feed/', {'lang': 'en'})

    assert response.status_code == 200
    slugs = [item['slug'] for item in response.json()['data']]
    assert slugs[:2] == [newer_created.slug, older_created.slug]


@pytest.mark.django_db
def test_article_feed_local_scope_filters_by_district(api_client, default_category):
    cache.clear()
    Article.objects.create(
        title='Suryapet Article',
        slug='suryapet-article',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Suryapet',
        coverage_level=Article.CoverageLevel.DISTRICT,
    )
    Article.objects.create(
        title='Hyderabad Article',
        slug='hyderabad-article',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Hyderabad',
        coverage_level=Article.CoverageLevel.DISTRICT,
    )
    Article.objects.create(
        title='State Article',
        slug='state-article',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        coverage_level=Article.CoverageLevel.STATE,
    )

    local = api_client.get('/api/v1/articles/feed/', {'scope': 'local', 'state': 'Telangana', 'district': 'Suryapet'})
    main = api_client.get('/api/v1/articles/feed/', {'scope': 'main', 'state': 'Telangana', 'district': 'Suryapet'})

    assert local.status_code == 200
    local_payload = local.json()['data']
    local_results = local_payload.get('results') if isinstance(local_payload, dict) else local_payload
    assert [item['slug'] for item in local_results] == ['suryapet-article']
    main_payload = main.json()['data']
    main_results = main_payload.get('results') if isinstance(main_payload, dict) else main_payload
    assert [item['slug'] for item in main_results] == ['state-article', 'suryapet-article']


@pytest.mark.django_db
def test_article_feed_main_scope_hides_unmatched_district_articles(api_client, default_category):
    cache.clear()
    now = timezone.now()
    Article.objects.create(
        title='Suryapet Local',
        slug='suryapet-local-main-scope',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now,
        language='en',
        state='Telangana',
        district='Suryapet',
        coverage_level=Article.CoverageLevel.DISTRICT,
    )
    Article.objects.create(
        title='Hyderabad Local',
        slug='hyderabad-local-main-scope',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now - timezone.timedelta(minutes=1),
        language='en',
        state='Telangana',
        district='Hyderabad',
        coverage_level=Article.CoverageLevel.DISTRICT,
    )

    main = api_client.get('/api/v1/articles/feed/', {'scope': 'main', 'lang': 'en', 'state': 'Telangana', 'district': 'Suryapet'})
    local = api_client.get('/api/v1/articles/feed/', {'scope': 'local', 'lang': 'en', 'state': 'Telangana', 'district': 'Suryapet'})

    assert main.status_code == 200
    main_slugs = [item['slug'] for item in main.json()['data']]
    assert 'suryapet-local-main-scope' in main_slugs
    assert 'hyderabad-local-main-scope' not in main_slugs

    assert local.status_code == 200
    local_slugs = [item['slug'] for item in local.json()['data']]
    assert 'suryapet-local-main-scope' in local_slugs
    assert 'hyderabad-local-main-scope' not in local_slugs


@pytest.mark.django_db
def test_article_feed_main_scope_keeps_only_matching_state_news(api_client, default_category):
    cache.clear()
    now = timezone.now()
    global_article = Article.objects.create(
        title='National Update',
        slug='national-update-state-filter',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now,
        language='en',
        coverage_level=Article.CoverageLevel.GLOBAL,
    )
    andhra_article = Article.objects.create(
        title='Andhra State Update',
        slug='andhra-state-update',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now - timezone.timedelta(minutes=1),
        language='en',
        state='Andhra Pradesh',
        coverage_level=Article.CoverageLevel.STATE,
    )
    telangana_article = Article.objects.create(
        title='Telangana State Update',
        slug='telangana-state-update-hidden',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now - timezone.timedelta(minutes=2),
        language='en',
        state='Telangana',
        coverage_level=Article.CoverageLevel.STATE,
    )
    legacy_telangana = Article.objects.create(
        title='Legacy Telangana Update',
        slug='legacy-telangana-hidden',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=now - timezone.timedelta(minutes=3),
        language='en',
        state='Telangana',
    )

    response = api_client.get('/api/v1/articles/feed/', {'scope': 'main', 'lang': 'en', 'state': 'Andhra Pradesh'})

    assert response.status_code == 200
    slugs = [item['slug'] for item in response.json()['data']]
    assert global_article.slug in slugs
    assert andhra_article.slug in slugs
    assert telangana_article.slug not in slugs
    assert legacy_telangana.slug not in slugs


@pytest.mark.django_db
def test_article_feed_local_scope_matches_village_text_when_metadata_missing(api_client, default_category):
    cache.clear()
    Article.objects.create(
        title='Kesaram road works begin',
        slug='kesaram-road-works',
        summary='Local update from Kesaram village in Suryapet',
        content='Kesaram residents welcomed the new road work.',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Suryapet',
        metadata={},
        coverage_level=Article.CoverageLevel.LOCAL,
    )
    Article.objects.create(
        title='Remote road works begin',
        slug='remote-road-works',
        summary='Local update from another village',
        content='Another village update.',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Suryapet',
        metadata={},
        coverage_level=Article.CoverageLevel.LOCAL,
    )

    response = api_client.get(
        '/api/v1/articles/feed/',
        {'scope': 'local', 'state': 'Telangana', 'district': 'Suryapet', 'village': 'Kesaram'},
    )

    assert response.status_code == 200
    payload = response.json()['data']
    results = payload.get('results') if isinstance(payload, dict) else payload
    assert [item['slug'] for item in results] == ['kesaram-road-works', 'remote-road-works']


@pytest.mark.django_db
def test_article_feed_local_scope_matches_subdistrict_text_when_metadata_missing(api_client, default_category):
    cache.clear()
    Article.objects.create(
        title='Mothey mandal school update',
        slug='mothey-school-update',
        summary='Education update from Mothey mandal',
        content='Mothey officials inspected the school.',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Suryapet',
        metadata={},
        coverage_level=Article.CoverageLevel.LOCAL,
    )
    Article.objects.create(
        title='Suryapet district update',
        slug='suryapet-district-update',
        summary='District-level update',
        content='General Suryapet update.',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Suryapet',
        metadata={},
        coverage_level=Article.CoverageLevel.DISTRICT,
    )

    response = api_client.get(
        '/api/v1/articles/feed/',
        {'scope': 'local', 'state': 'Telangana', 'district': 'Suryapet', 'subdistrict': 'Mothey'},
    )

    assert response.status_code == 200
    payload = response.json()['data']
    results = payload.get('results') if isinstance(payload, dict) else payload
    assert [item['slug'] for item in results] == ['mothey-school-update', 'suryapet-district-update']


@pytest.mark.django_db
def test_article_feed_local_scope_matches_canonical_village_without_legacy_text(api_client, default_category):
    cache.clear()
    state, district, subdistrict, village = _location_tree('canonical-feed')
    canonical = Article.objects.create(
        title='Canonical location story',
        slug='canonical-location-story',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='',
        district='',
        metadata={},
        location_tags=[],
        coverage_level=Article.CoverageLevel.LOCAL,
        canonical_village=village,
    )
    Article.objects.create(
        title='Other story',
        slug='other-canonical-story',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
    )

    response = api_client.get(
        '/api/v1/articles/feed/',
        {'scope': 'local', 'state': state.name_en, 'district': district.name_en, 'village': village.name_en},
    )

    assert response.status_code == 200
    payload = response.json()['data']
    results = payload.get('results') if isinstance(payload, dict) else payload
    assert [item['slug'] for item in results] == [canonical.slug]


@pytest.mark.django_db
def test_article_feed_canonical_village_ranks_above_canonical_district(api_client, default_category):
    cache.clear()
    state, district, subdistrict, village = _location_tree('canonical-rank')
    district_article = Article.objects.create(
        title='District level story',
        slug='district-level-story',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_district=district,
    )
    village_article = Article.objects.create(
        title='Village level story',
        slug='village-level-story',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_village=village,
    )

    response = api_client.get(
        '/api/v1/articles/feed/',
        {'scope': 'main', 'state': state.name_en, 'district': district.name_en, 'village': village.name_en},
    )

    assert response.status_code == 200
    payload = response.json()['data']
    results = payload.get('results') if isinstance(payload, dict) else payload
    slugs = [item['slug'] for item in results]
    assert village_article.slug in slugs
    assert district_article.slug in slugs
    assert slugs.index(village_article.slug) < slugs.index(district_article.slug)


@pytest.mark.django_db
def test_article_feed_canonical_matching_keeps_query_count_low(default_category):
    cache.clear()
    state, district, subdistrict, village = _location_tree('canonical-query-count')
    Article.objects.create(
        title='Canonical query count story',
        slug='canonical-query-count-story',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_village=village,
    )

    from apps.articles.selectors import get_feed_queryset
    with CaptureQueriesContext(connection) as ctx:
        list(get_feed_queryset(language='en', scope='local', state=state.name_en, district=district.name_en, village=village.name_en)[:20])

    assert len(ctx) <= 2

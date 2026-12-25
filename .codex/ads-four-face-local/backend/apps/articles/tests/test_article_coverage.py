import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village


pytestmark = pytest.mark.django_db


def _items(response):
    assert response.status_code == 200, response.content
    data = response.json()['data']
    return data.get('results') if isinstance(data, dict) else data


def _article(category, title, **overrides):
    data = {
        'title': title,
        'slug': title.lower().replace(' ', '-'),
        'summary': title,
        'content': f'{title} body',
        'category': category,
        'status': Article.StatusChoice.PUBLISHED,
        'published_at': timezone.now(),
        'language': 'en',
    }
    data.update(overrides)
    return Article.objects.create(**data)


@pytest.fixture
def category():
    return Category.objects.create(name='Coverage', slug='coverage')


@pytest.fixture
def location_tree():
    state = State.objects.create(name_en='Telangana', slug='telangana-coverage', code='TS-COV')
    district = District.objects.create(state=state, name_en='Vikarabad', slug='vikarabad-coverage', code='VK-COV')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Vikarabad Rural', slug='vikarabad-rural-coverage', code='VR-COV')
    village = Village.objects.create(subdistrict=subdistrict, name_en='Pudur', slug='pudur-coverage', lgd_village_code='PD-COV')
    return state, district, subdistrict, village


def test_article_coverage_visibility_for_local_district_state_and_global(category, location_tree):
    state, district, subdistrict, village = location_tree
    local = _article(
        category,
        'Pudur Local',
        coverage_level=Article.CoverageLevel.LOCAL,
        canonical_village=village,
    )
    district_item = _article(
        category,
        'Vikarabad District',
        coverage_level=Article.CoverageLevel.DISTRICT,
        canonical_district=district,
    )
    state_item = _article(
        category,
        'Telangana State',
        coverage_level=Article.CoverageLevel.STATE,
        canonical_state=state,
    )
    global_item = _article(category, 'Global Story', coverage_level=Article.CoverageLevel.GLOBAL)
    hidden = _article(
        category,
        'Other District',
        coverage_level=Article.CoverageLevel.DISTRICT,
        state='Telangana',
        district='Hyderabad',
    )

    response = APIClient().get('/api/v1/articles/feed/', {
        'lang': 'en',
        'state': state.name_en,
        'district': district.name_en,
        'subdistrict': subdistrict.name_en,
        'village': village.name_en,
        'page_size': 20,
    })

    ids = {item['id'] for item in _items(response)}
    assert {str(local.id), str(district_item.id), str(state_item.id), str(global_item.id)} <= ids
    assert str(hidden.id) not in ids


def test_article_coverage_hides_local_and_district_when_location_missing(category, location_tree):
    state, district, _subdistrict, village = location_tree
    _article(category, 'Local Hidden', coverage_level=Article.CoverageLevel.LOCAL, canonical_village=village)
    _article(category, 'District Hidden', coverage_level=Article.CoverageLevel.DISTRICT, canonical_district=district)
    global_item = _article(category, 'Global Visible', coverage_level=Article.CoverageLevel.GLOBAL)

    response = APIClient().get('/api/v1/articles/feed/', {'lang': 'en', 'page_size': 20})

    assert [item['id'] for item in _items(response)] == [str(global_item.id)]


def test_local_coverage_does_not_fall_back_to_district_wide_visibility(category, location_tree):
    state, district, _subdistrict, _village = location_tree
    local_city = _article(
        category,
        'Vikarabad City Local',
        coverage_level=Article.CoverageLevel.LOCAL,
        state=state.name_en,
        district=district.name_en,
        metadata={'city': 'Vikarabad Town'},
    )

    district_only_response = APIClient().get('/api/v1/articles/feed/', {
        'lang': 'en',
        'state': state.name_en,
        'district': district.name_en,
        'page_size': 20,
    })
    city_response = APIClient().get('/api/v1/articles/feed/', {
        'lang': 'en',
        'state': state.name_en,
        'district': district.name_en,
        'city': 'Vikarabad Town',
        'page_size': 20,
    })

    assert str(local_city.id) not in {item['id'] for item in _items(district_only_response)}
    assert str(local_city.id) in {item['id'] for item in _items(city_response)}


def test_unified_feed_respects_article_coverage(category, location_tree):
    _state, district, _subdistrict, village = location_tree
    visible = _article(
        category,
        'Visible Local Unified',
        coverage_level=Article.CoverageLevel.LOCAL,
        canonical_village=village,
    )
    hidden = _article(
        category,
        'Hidden District Unified',
        coverage_level=Article.CoverageLevel.DISTRICT,
        state='Telangana',
        district='Hyderabad',
    )

    response = APIClient().get('/api/v1/feed/', {
        'include': 'articles',
        'lang': 'en',
        'state': 'Telangana',
        'district': district.name_en,
        'village': village.name_en,
        'page_size': 20,
    })

    ids = {item['id'] for item in _items(response)}
    assert str(visible.id) in ids
    assert str(hidden.id) not in ids


def test_admin_state_only_article_publish_accepts_state_coverage(django_user_model, category, location_tree):
    state, _district, _subdistrict, _village = location_tree
    admin = django_user_model.objects.create_user(email='coverage-admin@example.com', password='pass12345', is_admin=True)
    client = APIClient()
    client.force_authenticate(user=admin)

    response = client.post('/admin/api/articles/', {
        'title': 'Telangana Wide Story',
        'summary': 'State-wide short news.',
        'content': 'State-wide full article.',
        'thumbnail_url': 'https://cdn.varadhi.example.com/articles/telangana.jpg',
        'category': str(category.id),
        'language': 'en',
        'status': Article.StatusChoice.PUBLISHED,
        'coverage_level': 'STATE',
        'state': state.name_en,
    }, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['coverage_level'] == Article.CoverageLevel.STATE
    assert data['district'] in {'', None}

    feed = APIClient().get('/api/v1/articles/feed/', {'lang': 'en', 'state': state.name_en, 'page_size': 20})
    assert data['id'] in {item['id'] for item in _items(feed)}


@pytest.mark.parametrize(
    ('coverage_level', 'payload', 'message'),
    [
        ('LOCAL', {}, 'LOCAL coverage requires a local location'),
        ('LOCAL', {'state': 'Telangana', 'district': 'Vikarabad'}, 'LOCAL coverage requires a local location'),
        ('DISTRICT', {'state': 'Telangana'}, 'DISTRICT coverage requires district'),
        ('STATE', {}, 'STATE coverage requires state'),
    ],
)
def test_admin_article_coverage_validation_errors(django_user_model, category, coverage_level, payload, message):
    admin = django_user_model.objects.create_user(email=f'{coverage_level.lower()}-admin@example.com', password='pass12345', is_admin=True)
    client = APIClient()
    client.force_authenticate(user=admin)
    base = {
        'title': f'{coverage_level} invalid story',
        'summary': 'Summary',
        'content': 'Body',
        'thumbnail_url': 'https://cdn.varadhi.example.com/articles/invalid.jpg',
        'category': str(category.id),
        'language': 'en',
        'status': Article.StatusChoice.DRAFT,
        'coverage_level': coverage_level,
    }
    base.update(payload)

    response = client.post('/admin/api/articles/', base, format='json')

    assert response.status_code == 400
    assert message in str(response.json()['errors']['details'])

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserFollowedLocation, UserRecentLocation
from apps.articles.models import Article
from apps.articles.services.recommendation import get_recommendations_for_user
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village


@pytest.fixture
def location_tree(db):
    state = State.objects.create(name_en='Telangana', slug='profile-telangana', code='PTS')
    district = District.objects.create(state=state, name_en='Suryapet', slug='profile-suryapet', code='PSP')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', slug='profile-mothey', code='PMT')
    village = Village.objects.create(subdistrict=subdistrict, name_en='Kesaram', slug='profile-kesaram', lgd_village_code='PVG')
    other_district = District.objects.create(state=state, name_en='Hyderabad', slug='profile-hyderabad', code='PHYD')
    return state, district, subdistrict, village, other_district


@pytest.fixture
def user(db, django_user_model):
    return django_user_model.objects.create_user(email='canonical-location@example.com', password='pass12345')


@pytest.fixture
def auth_client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.mark.django_db
def test_authenticated_user_can_update_and_get_canonical_profile(auth_client, user, location_tree):
    state, district, subdistrict, village, _other = location_tree

    response = auth_client.patch('/api/v1/auth/locations/profile/', {'village_id': str(village.id)}, format='json')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['location_type'] == 'village'
    assert data['village']['name_en'] == 'Kesaram'
    assert data['district']['name_en'] == 'Suryapet'
    user.refresh_from_db()
    assert user.canonical_village_id == village.id
    assert user.canonical_state_id is None
    assert user.location_state == state.name_en
    assert user.location_district == district.name_en
    assert user.location_subdistrict == subdistrict.name_en
    assert user.location_village == village.name_en

    get_response = auth_client.get('/api/v1/auth/locations/profile/')
    assert get_response.status_code == 200
    assert get_response.json()['data']['village']['id'] == str(village.id)


@pytest.mark.django_db
def test_location_profile_rejects_inconsistent_hierarchy(auth_client, location_tree):
    _state, _district, _subdistrict, village, other_district = location_tree

    response = auth_client.patch(
        '/api/v1/auth/locations/profile/',
        {'district_id': str(other_district.id), 'village_id': str(village.id)},
        format='json',
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_guest_location_profile_is_session_backed(location_tree):
    _state, _district, _subdistrict, village, _other = location_tree
    client = APIClient()

    response = client.patch('/api/v1/auth/locations/guest/', {'village_id': str(village.id)}, format='json')

    assert response.status_code == 200, response.content
    assert response.json()['data']['village']['name_en'] == 'Kesaram'
    get_response = client.get('/api/v1/auth/locations/guest/')
    assert get_response.status_code == 200
    assert get_response.json()['data']['village']['id'] == str(village.id)


@pytest.mark.django_db
def test_follow_and_unfollow_location(auth_client, user, location_tree):
    _state, district, _subdistrict, _village, _other = location_tree

    response = auth_client.post('/api/v1/auth/locations/followed/', {'district_id': str(district.id), 'label': 'native'}, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['location_type'] == 'district'
    assert data['location_name'] == 'Suryapet'
    assert UserFollowedLocation.objects.filter(user=user, district=district, is_active=True).exists()

    list_response = auth_client.get('/api/v1/auth/locations/followed/')
    assert list_response.status_code == 200
    assert len(list_response.json()['data']) == 1

    delete_response = auth_client.delete(f"/api/v1/auth/locations/followed/{data['id']}/")
    assert delete_response.status_code == 204
    assert not UserFollowedLocation.objects.get(id=data['id']).is_active


@pytest.mark.django_db
def test_recent_locations_populated_from_profile_update(auth_client, user, location_tree):
    _state, _district, _subdistrict, village, _other = location_tree

    response = auth_client.patch('/api/v1/auth/locations/profile/', {'village_id': str(village.id)}, format='json')

    assert response.status_code == 200
    assert UserRecentLocation.objects.filter(user=user, village=village).exists()
    recent = auth_client.get('/api/v1/auth/locations/recent/')
    assert recent.status_code == 200
    assert recent.json()['data'][0]['location_name'] == 'Kesaram'


@pytest.mark.django_db
def test_feed_uses_canonical_user_profile_location(auth_client, user, location_tree):
    cache.clear()
    _state, district, _subdistrict, village, _other = location_tree
    user.canonical_village = village
    user.save(update_fields=['canonical_village', 'updated_at'])
    category = Category.objects.create(name='Local', slug='canonical-user-feed')
    local = Article.objects.create(
        title='Canonical user local feed',
        slug='canonical-user-local-feed',
        content='x',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_village=village,
    )
    Article.objects.create(
        title='District only feed',
        slug='district-only-feed',
        content='x',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_district=district,
    )

    response = auth_client.get('/api/v1/articles/feed/', {'scope': 'local', 'lang': 'en'})

    assert response.status_code == 200, response.content
    payload = response.json()['data']
    results = payload.get('results') if isinstance(payload, dict) else payload
    assert results[0]['slug'] == local.slug


@pytest.mark.django_db
def test_recommendations_use_canonical_user_profile_location(user, location_tree):
    cache.clear()
    _state, _district, _subdistrict, village, _other = location_tree
    user.canonical_village = village
    user.save(update_fields=['canonical_village', 'updated_at'])
    category = Category.objects.create(name='Recommendation', slug='canonical-user-rec')
    local = Article.objects.create(
        title='Canonical user recommendation',
        slug='canonical-user-recommendation',
        content='x',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_village=village,
        view_count=1,
    )
    Article.objects.create(
        title='Remote popular recommendation',
        slug='remote-popular-recommendation',
        content='x',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        view_count=1000,
    )

    results = get_recommendations_for_user(user, limit=2)

    assert results[0].id == local.id

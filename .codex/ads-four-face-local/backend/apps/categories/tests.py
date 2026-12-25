import pytest
from rest_framework.test import APIClient

from apps.categories.admin import CategoryAdminForm
from apps.categories.models import Category
from apps.categories.serializers import CategorySerializer


def _admin_client(django_user_model):
    user = django_user_model.objects.create_user(
        email='category-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _payload(slug='local-news'):
    return {
        'name': 'Local News',
        'slug': slug,
        'name_translations': {'te': 'స్థానిక వార్తలు'},
        'description': 'Local updates',
        'icon_url': '',
        'color_hex': '#1A237E',
        'sort_order': 1,
        'is_active': True,
    }


@pytest.mark.django_db
def test_admin_category_post_without_lang_returns_201(django_user_model):
    response = _admin_client(django_user_model).post(
        '/api/v1/categories/admin/',
        _payload('local-news'),
        format='json',
    )

    assert response.status_code == 201, response.content
    assert response.json()['data']['display_name'] == 'Local News'


@pytest.mark.django_db
def test_canonical_admin_category_get_list_and_detail(django_user_model):
    active = Category.objects.create(
        name='Active Admin Category',
        slug='active-admin-category',
        description='Shown in public app',
        is_active=True,
    )
    inactive = Category.objects.create(
        name='Inactive Admin Category',
        slug='inactive-admin-category',
        description='Hidden from public app',
        is_active=False,
    )
    client = _admin_client(django_user_model)

    listed = client.get('/admin/api/categories/')
    detail = client.get(f'/admin/api/categories/{inactive.slug}/')

    assert listed.status_code == 200, listed.content
    slugs = {item['slug'] for item in listed.json()['data']}
    assert active.slug in slugs
    assert inactive.slug in slugs
    assert listed.json()['data'][0]['description'] is not None
    assert 'is_active' in listed.json()['data'][0]
    assert detail.status_code == 200, detail.content
    assert detail.json()['data']['slug'] == inactive.slug
    assert detail.json()['data']['is_active'] is False


@pytest.mark.django_db
def test_admin_category_post_with_english_lang_returns_201(django_user_model):
    response = _admin_client(django_user_model).post(
        '/api/v1/categories/admin/?lang=en',
        _payload('english-news'),
        format='json',
    )

    assert response.status_code == 201, response.content
    assert response.json()['data']['display_name'] == 'Local News'


@pytest.mark.django_db
def test_admin_category_post_with_telugu_lang_returns_201(django_user_model):
    response = _admin_client(django_user_model).post(
        '/api/v1/categories/admin/?lang=te',
        _payload('telugu-news'),
        format='json',
    )

    assert response.status_code == 201, response.content
    assert response.json()['data']['display_name'] == 'స్థానిక వార్తలు'


@pytest.mark.django_db
def test_admin_category_post_duplicate_name_returns_400(django_user_model):
    Category.objects.create(name='Technology', slug='technology')
    payload = _payload('technology-new')
    payload['name'] = 'Technology'

    response = _admin_client(django_user_model).post(
        '/api/v1/categories/admin/',
        payload,
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['code'] == 400
    assert 'already exists' in str(response.json()['errors']['details']).lower()


@pytest.mark.django_db
def test_admin_category_post_duplicate_slug_returns_400(django_user_model):
    Category.objects.create(name='Technology', slug='technology')
    payload = _payload('technology')
    payload['name'] = 'Tech Updates'

    response = _admin_client(django_user_model).post(
        '/api/v1/categories/admin/',
        payload,
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['code'] == 400
    assert 'already exists' in str(response.json()['errors']['details']).lower()


@pytest.mark.django_db
def test_django_admin_category_form_duplicate_name_is_invalid():
    Category.objects.create(name='Technology', slug='technology')

    form = CategoryAdminForm(data={
        'name': 'Technology',
        'slug': 'technology-new',
        'name_translations': '{}',
        'description': '',
        'icon_url': '',
        'color_hex': '#1A237E',
        'sort_order': 1,
        'is_active': True,
    })

    assert not form.is_valid()
    assert 'name' in form.errors
    assert 'already exists' in str(form.errors['name']).lower()


@pytest.mark.django_db
def test_django_admin_category_form_duplicate_slug_is_invalid():
    Category.objects.create(name='Technology', slug='technology')

    form = CategoryAdminForm(data={
        'name': 'Tech Updates',
        'slug': 'technology',
        'name_translations': '{}',
        'description': '',
        'icon_url': '',
        'color_hex': '#1A237E',
        'sort_order': 1,
        'is_active': True,
    })

    assert not form.is_valid()
    assert 'slug' in form.errors
    assert 'already exists' in str(form.errors['slug']).lower()


@pytest.mark.django_db
def test_category_serializer_without_request_context_defaults_to_english():
    category = Category.objects.create(
        name='Sports',
        slug='sports',
        name_translations={'te': 'క్రీడలు'},
    )

    data = CategorySerializer(category).data

    assert data['display_name'] == 'Sports'


@pytest.mark.django_db
def test_public_categories_endpoint_still_works():
    Category.objects.create(name='Public Category', slug='public-category', is_active=True)

    response = APIClient().get('/api/v1/categories/')

    assert response.status_code == 200, response.content
    assert response.json()['data'][0]['display_name'] == 'Public Category'


@pytest.mark.django_db
def test_public_categories_endpoint_handles_stringified_name_translations():
    Category.objects.create(
        name='String Category',
        slug='string-category',
        name_translations='{"te": "Telugu Local"}',
        is_active=True,
    )

    response = APIClient().get('/api/v1/categories/?lang=te')

    assert response.status_code == 200, response.content
    assert response.json()['data'][0]['display_name'] == 'Telugu Local'


@pytest.mark.django_db
def test_public_categories_endpoint_handles_invalid_string_name_translations():
    Category.objects.create(
        name='Invalid Translation Category',
        slug='invalid-translation-category',
        name_translations='not-json',
        is_active=True,
    )

    response = APIClient().get('/api/v1/categories/?lang=xx')

    assert response.status_code == 200, response.content
    assert response.json()['data'][0]['display_name'] == 'Invalid Translation Category'

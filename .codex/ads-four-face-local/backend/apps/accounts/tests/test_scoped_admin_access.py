import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.fixture
def full_admin(db):
    return get_user_model().objects.create_user(
        email='scope-admin@example.com',
        password='StrongPass123!',
        is_admin=True,
        is_staff=True,
    )


@pytest.fixture
def content_staff(db):
    return get_user_model().objects.create_user(
        email='content-staff@example.com',
        password='StrongPass123!',
        full_name='Content Staff',
        admin_modules=['articles', 'ugc'],
    )


@pytest.mark.django_db
def test_admin_can_create_content_staff_with_default_modules(full_admin):
    response = _client_for(full_admin).post(
        '/admin/api/users/',
        {
            'email': 'new-content-staff@example.com',
            'full_name': 'New Content Staff',
            'password': 'StrongPass123!',
            'role': 'content_staff',
            'status': 'active',
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    user = get_user_model().objects.get(email='new-content-staff@example.com')
    assert user.admin_modules == ['articles', 'ugc']
    assert user.is_admin is False
    assert user.is_staff is False
    assert user.is_contributor is False
    assert response.json()['data']['admin_modules'] == ['articles', 'ugc']


@pytest.mark.django_db
def test_login_returns_content_staff_modules(content_staff):
    response = APIClient().post(
        '/api/v1/auth/login/',
        {
            'email': content_staff.email,
            'password': 'StrongPass123!',
            'device_id': 'content-staff-web',
            'device_name': 'Admin Portal',
            'device_type': 'web',
        },
        format='json',
    )

    assert response.status_code == 200, response.content
    user_data = response.json()['data']['user']
    assert user_data['is_admin'] is False
    assert user_data['admin_modules'] == ['articles', 'ugc']


@pytest.mark.django_db
def test_content_staff_can_access_articles_and_ugc_but_not_other_admin_modules(content_staff):
    client = _client_for(content_staff)

    assert client.get('/admin/api/articles/').status_code == 200
    assert client.get('/admin/api/ugc/dashboard/').status_code == 200
    assert client.get('/admin/api/users/').status_code == 403
    assert client.get('/admin/api/epapers/').status_code == 403
    assert client.get('/admin/api/notifications/').status_code == 403


@pytest.mark.django_db
def test_content_staff_can_read_but_not_manage_reference_data(content_staff):
    client = _client_for(content_staff)

    assert client.get('/admin/api/categories/').status_code == 200
    assert client.get('/admin/api/locations/states/').status_code == 200
    assert client.post('/admin/api/categories/', {}, format='json').status_code == 403
    assert client.post('/admin/api/locations/states/', {}, format='json').status_code == 403


@pytest.mark.django_db
def test_single_module_assignment_is_enforced(db):
    article_staff = get_user_model().objects.create_user(
        email='article-only@example.com',
        password='StrongPass123!',
        admin_modules=['articles'],
    )
    client = _client_for(article_staff)

    assert client.get('/admin/api/articles/').status_code == 200
    assert client.get('/admin/api/ugc/dashboard/').status_code == 403

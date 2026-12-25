from types import SimpleNamespace

import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.core.query_params import query_int


@pytest.mark.parametrize('value', ['abc', '', '1.5', 'NaN', '999999999999999999999999999'])
def test_query_integer_returns_field_error(value):
    request = SimpleNamespace(query_params={'days': value})
    with pytest.raises(ValidationError) as exc:
        query_int(request, 'days', 7, min_value=1, max_value=90)
    assert 'days' in exc.value.detail


def test_valid_query_integer_and_default():
    assert query_int(SimpleNamespace(query_params={}), 'days', 7) == 7
    assert query_int(SimpleNamespace(query_params={'days': '30'}), 'days', 7) == 30


@pytest.mark.django_db
@pytest.mark.parametrize('url,param', [
    ('/api/v1/auth/locations/suggested/', 'limit'),
    ('/api/v1/analytics/dashboard/', 'days'),
    ('/admin/api/analytics/content/', 'days'),
    ('/admin/api/search/trending/', 'limit'),
    ('/api/v1/articles/video-feed/', 'page_size'),
])
def test_bad_numeric_query_never_returns_500(url, param, django_user_model):
    user = django_user_model.objects.create_user(email='numeric-admin@example.com', password='password', is_admin=True)
    client = APIClient()
    client.force_authenticate(user)
    response = client.get(url, {param: 'abc'})
    assert response.status_code == 400, response.content
    assert param in response.json()['errors']['details']


@pytest.mark.django_db
def test_anonymous_feed_page_is_validated_before_cache_lookup():
    response = APIClient().get('/api/v1/articles/feed/', {'page': 'abc'})
    assert response.status_code == 400, response.content
    assert 'page' in response.json()['errors']['details']

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article
from apps.categories.models import Category


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()


@pytest.fixture
def article(db):
    category = Category.objects.create(name='Local', slug='local')
    return Article.objects.create(
        title='Local Update',
        slug='local-update',
        summary='Local update summary',
        content='Local update body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
    )


@pytest.mark.django_db
def test_anonymous_recommendation_tracking_requires_session_id(article):
    response = APIClient().post(
        '/api/v1/articles/recommendation/impression/',
        {'article_id': str(article.id)},
        format='json',
    )

    assert response.status_code == 400
    assert response.json()['errors']['details']['error'] == 'session_id required'


@pytest.mark.django_db
def test_anonymous_recommendation_tracking_rejects_invalid_session_id(article):
    response = APIClient().post(
        '/api/v1/articles/recommendation/click/',
        {'article_id': str(article.id), 'session_id': 'bad space'},
        format='json',
    )

    assert response.status_code == 400
    assert response.json()['errors']['details']['error'] == 'invalid session_id'


@pytest.mark.django_db
def test_anonymous_recommendation_tracking_accepts_valid_session_id(article):
    response = APIClient().post(
        '/api/v1/articles/recommendation/impression/',
        {'article_id': str(article.id), 'session_id': 'session-1234'},
        format='json',
    )

    assert response.status_code == 200
    assert response.json()['data']['status'] == 'ok'


@pytest.mark.django_db
def test_anonymous_recommendation_dwell_accepts_valid_session_id(article):
    response = APIClient().post(
        '/api/v1/articles/recommendation/dwell/',
        {'article_id': str(article.id), 'seconds': 12, 'session_id': 'session-1234'},
        format='json',
    )

    assert response.status_code == 200
    assert response.json()['data']['status'] == 'ok'


@pytest.mark.django_db
def test_authenticated_recommendation_tracking_does_not_require_session_id(article, django_user_model):
    user = django_user_model.objects.create_user(email='rec-user@example.com', password='pass12345')
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        '/api/v1/articles/recommendation/click/',
        {'article_id': str(article.id)},
        format='json',
    )

    assert response.status_code == 200
    assert response.json()['data']['status'] == 'ok'

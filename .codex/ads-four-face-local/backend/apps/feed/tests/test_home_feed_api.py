import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article
from apps.categories.models import Category


@pytest.mark.django_db
def test_home_feed_returns_sections_and_offline_hints():
    category = Category.objects.create(name='Home Local', slug='home-local')
    Article.objects.create(
        title='Home Story',
        slug='home-story',
        content='Home body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        state='Telangana',
        district='Suryapet',
    )
    user = get_user_model().objects.create_user(
        email='home-feed@example.com',
        password='pass12345',
        preferred_language='en',
    )
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.get('/api/v1/feed/home/?state=Telangana&district=Suryapet&mode=lite&limit=5')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['mode'] == 'lite'
    assert data['offline_support']['analytics_bulk_endpoint'] == '/api/v1/analytics/events/bulk/'
    assert {'personalized', 'local'} <= {section['key'] for section in data['sections']}
    assert data['sections'][0]['items'][0]['metadata']['share_url'].endswith('/article/home-story/')

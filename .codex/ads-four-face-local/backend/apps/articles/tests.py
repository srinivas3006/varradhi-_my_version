from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.articles.models import Article
from apps.categories.models import Category


@override_settings(
    CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'feed-tests',
        }
    }
)
class FeedAPITests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            email='feeduser@example.com',
            password='StrongPass123!',
            full_name='Feed User',
        )
        self.category = Category.objects.create(name='Sports', slug='sports')
        Article.objects.create(
            title='Feed Article 1',
            slug='feed-article-1',
            summary='Summary',
            content='Long content for feed article',
            category=self.category,
            status=Article.StatusChoice.PUBLISHED,
            published_at=timezone.now(),
            language='en',
        )

    def test_feed_endpoint_returns_articles(self):
        resp = self.client.get('/api/v1/articles/feed/?lang=en')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        body = resp.json()
        self.assertIn('data', body)
        self.assertIsInstance(body['data'], list)
        self.assertGreaterEqual(len(body['data']), 1)

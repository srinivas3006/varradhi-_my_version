from django.test import TestCase
from django.utils import timezone

from apps.articles.selectors import get_feed_queryset
from apps.articles.models import Article
from apps.categories.models import Category
from django.db import connection


class TagMatchSelectorsTest(TestCase):
    def setUp(self):
        self.cat = Category.objects.create(name='General', slug='general')

    def test_tag_match_increases_article_score_for_district(self):
        if connection.vendor != 'postgresql':
            self.skipTest('JSONField contains lookup not supported on this DB backend')
        now = timezone.now()
        # Article with matching location_tags
        a1 = Article.objects.create(
            title='Hyderabad local news',
            slug='hyderabad-local-news',
            content='Details',
            category=self.cat,
            status=Article.StatusChoice.PUBLISHED,
            published_at=now,
            language='en',
            priority_score=0.0,
            location_tags=['Hyderabad', 'Telangana'],
        )

        # Article without matching tags
        a2 = Article.objects.create(
            title='Other city news',
            slug='other-city-news',
            content='Other details',
            category=self.cat,
            status=Article.StatusChoice.PUBLISHED,
            published_at=now,
            language='en',
            priority_score=0.0,
            location_tags=['Mumbai'],
        )

        qs = get_feed_queryset(user=None, language='en', category_slug=None, state='Telangana', district='Hyderabad')
        scores = {row.id: float(row.feed_score) for row in qs}
        self.assertGreater(scores[a1.id], scores[a2.id])

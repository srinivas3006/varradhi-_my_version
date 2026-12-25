from django.test import TestCase
from django.utils import timezone
from django.contrib.auth import get_user_model

from apps.articles.models import Article
from apps.categories.models import Category
from apps.articles.selectors import get_feed_queryset


class SelectorScoringTests(TestCase):
    def setUp(self):
        self.cat = Category.objects.create(name='Test', slug='test')
        now = timezone.now()
        # Article with village tag
        self.a_village = Article.objects.create(
            title='Kesaram local protest', slug='kesaram-1', content='x', category=self.cat,
            status=Article.StatusChoice.PUBLISHED, published_at=now, language='en', location_tags=['Kesaram', 'Telangana'], priority_score=0.0
        )
        # Article with city tag
        self.a_city = Article.objects.create(
            title='Suryapet market closed', slug='suryapet-1', content='x', category=self.cat,
            status=Article.StatusChoice.PUBLISHED, published_at=now, language='en', location_tags=['Suryapet', 'Telangana'], priority_score=0.0
        )
        # Article with district field (title intentionally avoids city/village tokens)
        self.a_district = Article.objects.create(
            title='District-level council update', slug='suryapet-2', content='x', category=self.cat,
            status=Article.StatusChoice.PUBLISHED, published_at=now, language='en', district='Suryapet', state='Telangana', priority_score=0.0
        )

        User = get_user_model()
        self.user = User.objects.create_user(email='reader@test.local', password='pass')
        # set user location to match village/city/district
        self.user.location_village = 'Kesaram'
        self.user.location_city = 'Suryapet'
        self.user.location_district = 'Suryapet'
        self.user.location_state = 'Telangana'
        self.user.save()

    def test_feed_ordering_prefers_village_then_city_then_district(self):
        qs = get_feed_queryset(user=self.user, language='all').filter(id__in=[self.a_village.id, self.a_city.id, self.a_district.id])
        scores = {str(row.id): float(getattr(row, 'feed_score', 0.0)) for row in qs}
        # Ensure village score > city score > district score
        v_score = scores.get(str(self.a_village.id), 0.0)
        c_score = scores.get(str(self.a_city.id), 0.0)
        d_score = scores.get(str(self.a_district.id), 0.0)
        self.assertGreater(v_score, c_score)
        self.assertGreater(c_score, d_score)

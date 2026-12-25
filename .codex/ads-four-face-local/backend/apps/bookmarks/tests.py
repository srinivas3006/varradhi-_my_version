from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.articles.models import Article
from apps.bookmarks.models import Bookmark
from apps.categories.models import Category
from apps.ugc.models import UGCBookmark, UGCUserProfile, UserNewsSubmission


@override_settings(
    CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'bookmark-tests',
        }
    }
)
class BookmarkAPITests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            email='bookmarkuser@example.com',
            password='StrongPass123!',
            full_name='Bookmark User',
        )
        self.admin_user = User.objects.create_user(
            email='bookmarkadmin@example.com',
            password='StrongPass123!',
            full_name='Bookmark Admin',
            is_staff=True,
            is_admin=True,
        )
        self.category = Category.objects.create(name='World', slug='world')
        self.article = Article.objects.create(
            title='Bookmark Article',
            slug='bookmark-article',
            summary='Summary',
            content='Bookmark content',
            category=self.category,
            status=Article.StatusChoice.PUBLISHED,
            published_at=timezone.now(),
            language='en',
        )

    def test_bookmark_create_and_delete(self):
        self.client.force_authenticate(user=self.user)

        create_resp = self.client.post('/api/v1/bookmarks/', {'article_id': str(self.article.id)}, format='json')
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)

        bookmark = Bookmark.objects.get(user=self.user, article=self.article)
        delete_resp = self.client.delete(f'/api/v1/bookmarks/{bookmark.id}/')
        self.assertEqual(delete_resp.status_code, status.HTTP_204_NO_CONTENT)

    def test_bookmark_list_returns_saved_articles(self):
        self.client.force_authenticate(user=self.user)
        Bookmark.objects.create(user=self.user, article=self.article)

        response = self.client.get('/api/v1/bookmarks/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['results']), 1)
        self.assertEqual(response.data['results'][0]['article']['id'], str(self.article.id))
        article = response.data['results'][0]['article']
        self.assertTrue(article['is_bookmarked'])
        self.assertTrue(article['share_url'].endswith('/article/bookmark-article/'))
        self.assertIn('village', article)
        self.assertIn('subdistrict', article)

    def test_bookmark_list_combines_articles_and_ugc(self):
        self.client.force_authenticate(user=self.user)
        article_bookmark = Bookmark.objects.create(user=self.user, article=self.article)
        submission = UserNewsSubmission.objects.create(
            user=self.admin_user,
            mobile='9876543210',
            title='Saved citizen report',
            description='Citizen report description.',
            content_type=UserNewsSubmission.ContentType.TEXT,
            location_lat='17.385044',
            location_lon='78.486671',
            status=UserNewsSubmission.Status.APPROVED,
            mobile_verified=True,
        )
        ugc_bookmark = UGCBookmark.objects.create(user=self.user, submission=submission)

        response = self.client.get('/api/v1/bookmarks/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        items = response.data['results']
        self.assertEqual({item['feed_item_type'] for item in items}, {'article', 'ugc'})
        article_item = next(item for item in items if item['feed_item_type'] == 'article')
        ugc_item = next(item for item in items if item['feed_item_type'] == 'ugc')
        self.assertEqual(article_item['id'], str(article_bookmark.id))
        self.assertEqual(article_item['content_id'], str(self.article.id))
        self.assertIsNone(article_item['ugc'])
        self.assertTrue(article_item['article']['is_bookmarked'])
        self.assertEqual(ugc_item['id'], str(ugc_bookmark.id))
        self.assertEqual(ugc_item['content_id'], str(submission.id))
        self.assertIsNone(ugc_item['article'])
        self.assertTrue(ugc_item['ugc']['is_bookmarked'])

    def test_combined_bookmarks_cursor_paginates_without_duplicates(self):
        self.client.force_authenticate(user=self.user)
        Bookmark.objects.create(user=self.user, article=self.article)
        submission = UserNewsSubmission.objects.create(
            user=self.admin_user,
            mobile='9876543210',
            title='Paginated citizen report',
            description='Citizen report description.',
            content_type=UserNewsSubmission.ContentType.TEXT,
            location_lat='17.385044',
            location_lon='78.486671',
            status=UserNewsSubmission.Status.APPROVED,
            mobile_verified=True,
        )
        UGCBookmark.objects.create(user=self.user, submission=submission)

        first = self.client.get('/api/v1/bookmarks/?page_size=1')
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(len(first.data['results']), 1)
        self.assertIsNotNone(first.data['next'])

        second = self.client.get(first.data['next'])
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(len(second.data['results']), 1)
        self.assertNotEqual(first.data['results'][0]['id'], second.data['results'][0]['id'])
        self.assertIsNotNone(second.data['previous'])

        previous = self.client.get(second.data['previous'])
        self.assertEqual(previous.status_code, status.HTTP_200_OK)
        self.assertEqual(previous.data['results'][0]['id'], first.data['results'][0]['id'])

    def test_combined_delete_accepts_ugc_bookmark_id(self):
        self.client.force_authenticate(user=self.user)
        submission = UserNewsSubmission.objects.create(
            user=self.admin_user,
            mobile='9876543210',
            title='Delete saved citizen report',
            description='Citizen report description.',
            content_type=UserNewsSubmission.ContentType.TEXT,
            location_lat='17.385044',
            location_lon='78.486671',
            status=UserNewsSubmission.Status.APPROVED,
            mobile_verified=True,
        )
        bookmark = UGCBookmark.objects.create(user=self.user, submission=submission)

        response = self.client.delete(f'/api/v1/bookmarks/{bookmark.id}/')

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(UGCBookmark.objects.filter(id=bookmark.id).exists())

    def test_combined_bookmarks_hide_non_public_and_blocked_ugc(self):
        self.client.force_authenticate(user=self.user)
        pending = UserNewsSubmission.objects.create(
            user=self.admin_user,
            mobile='9876543210',
            title='Pending citizen report',
            description='Citizen report description.',
            content_type=UserNewsSubmission.ContentType.TEXT,
            location_lat='17.385044',
            location_lon='78.486671',
            status=UserNewsSubmission.Status.PENDING_REVIEW,
            mobile_verified=True,
        )
        UGCBookmark.objects.create(user=self.user, submission=pending)
        UGCUserProfile.objects.create(user=self.admin_user, is_blocked_uploader=True)
        blocked_user = get_user_model().objects.create_user(
            email='blocked-reporter@example.com',
            password='StrongPass123!',
            full_name='Blocked Reporter',
        )
        UGCUserProfile.objects.create(user=blocked_user, is_blocked_uploader=True)
        blocked_submission = UserNewsSubmission.objects.create(
            user=blocked_user,
            mobile='9876543211',
            title='Blocked citizen report',
            description='Citizen report description.',
            content_type=UserNewsSubmission.ContentType.TEXT,
            location_lat='17.385044',
            location_lon='78.486671',
            status=UserNewsSubmission.Status.APPROVED,
            mobile_verified=True,
        )
        UGCBookmark.objects.create(user=self.user, submission=blocked_submission)

        response = self.client.get('/api/v1/bookmarks/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['results'], [])

    def test_admin_can_list_and_retrieve_bookmarks(self):
        bookmark = Bookmark.objects.create(user=self.user, article=self.article)
        self.client.force_authenticate(user=self.admin_user)

        listed = self.client.get(f'/admin/api/bookmarks/?user={self.user.id}&article={self.article.id}')
        detail = self.client.get(f'/admin/api/bookmarks/{bookmark.id}/')

        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertEqual(listed.data['results'][0]['id'], str(bookmark.id))
        self.assertEqual(listed.data['results'][0]['user_email'], self.user.email)
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data['id'], str(bookmark.id))

    def test_bookmark_admin_endpoints_require_admin(self):
        self.assertIn(self.client.get('/admin/api/bookmarks/').status_code, {401, 403})

        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.client.get('/admin/api/bookmarks/').status_code, status.HTTP_403_FORBIDDEN)

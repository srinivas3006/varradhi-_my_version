import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article, Blog
from apps.articles.services.publishing_service import PublishingService
from apps.categories.models import Category


pytestmark = pytest.mark.django_db


@pytest.fixture
def category():
    return Category.objects.create(slug='schedule-proof', name='Schedule Proof')


def _article(category, slug, scheduled_at):
    return Article.objects.create(
        title=slug.replace('-', ' ').title(),
        slug=slug,
        summary='Scheduled summary',
        content='Scheduled content',
        category=category,
        status=Article.StatusChoice.SCHEDULED,
        scheduled_at=scheduled_at,
        language='en',
    )


def test_scheduled_article_not_public_before_due_time(category):
    _article(category, 'future-scheduled-article', timezone.now() + timezone.timedelta(hours=1))

    response = APIClient().get('/api/v1/articles/future-scheduled-article/')

    assert response.status_code == 404


def test_publishing_service_publishes_due_articles_idempotently(category):
    due = _article(category, 'due-scheduled-article', timezone.now() - timezone.timedelta(minutes=5))
    future = _article(category, 'future-scheduled-article-2', timezone.now() + timezone.timedelta(hours=1))

    service = PublishingService()
    service.run(task_self=None)
    service.run(task_self=None)

    due.refresh_from_db()
    future.refresh_from_db()
    assert due.status == Article.StatusChoice.PUBLISHED
    assert due.published_at is not None
    assert due.scheduled_at is None
    assert future.status == Article.StatusChoice.SCHEDULED
    assert future.published_at is None


def test_publishing_service_publishes_due_blogs_only(category, django_user_model):
    author = django_user_model.objects.create_user(email='blogger@example.com', password='pass12345')
    due = Blog.objects.create(
        title='Due Blog',
        slug='due-blog',
        content='Short content',
        author=author,
        category=category,
        scheduled_at=timezone.now() - timezone.timedelta(minutes=5),
    )
    future = Blog.objects.create(
        title='Future Blog',
        slug='future-blog',
        content='Short content',
        author=author,
        category=category,
        scheduled_at=timezone.now() + timezone.timedelta(hours=1),
    )

    PublishingService().run(task_self=None)

    due.refresh_from_db()
    future.refresh_from_db()
    assert due.is_published is True
    assert due.published_at is not None
    assert future.is_published is False
    titles = [item['title'] for item in APIClient().get('/api/v1/articles/blogs/').json()['data']]
    assert titles == ['Due Blog']


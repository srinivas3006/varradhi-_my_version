import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import Article, ArticleReport
from apps.articles.services.reaction_service import ArticleReactionService
from apps.categories.models import Category

pytestmark = pytest.mark.django_db


@pytest.fixture
def article():
    category = Category.objects.create(name='Report Category', slug='report-category', is_active=True)
    return Article.objects.create(
        title='Reportable Story',
        slug='reportable-story',
        content='Published story content',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
    )


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(
        email='article-reporter@example.com',
        password='StrongPass123!',
    )


def _client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_authenticated_user_can_report_published_article(article, user):
    response = _client(user).post(
        f'/api/v1/articles/{article.id}/report/',
        {'reason': 'misinformation', 'notes': 'Incorrect claim.'},
        format='json',
    )

    assert response.status_code == 201, response.content
    assert response.json()['data']['article_id'] == str(article.id)
    assert response.json()['data']['status'] == ArticleReport.Status.PENDING
    assert ArticleReport.objects.filter(article=article, reporter=user).count() == 1


def test_guest_can_report_published_article_with_device_id(article):
    response = APIClient().post(
        f'/api/v1/articles/{article.id}/report/',
        {'reason': 'other', 'notes': 'Mistakes observed - wrong place.'},
        format='json',
        HTTP_X_DEVICE_ID='guest-report-device',
    )

    assert response.status_code == 201, response.content
    guest_hash = ArticleReactionService.hash_guest_actor('guest-report-device')
    assert ArticleReport.objects.filter(article=article, reporter__isnull=True, guest_actor_hash=guest_hash).count() == 1


def test_duplicate_article_report_is_rejected(article, user):
    client = _client(user)
    payload = {'reason': 'spam'}
    assert client.post(f'/api/v1/articles/{article.id}/report/', payload, format='json').status_code == 201

    duplicate = client.post(f'/api/v1/articles/{article.id}/report/', payload, format='json')

    assert duplicate.status_code == 400
    assert duplicate.json()['errors']['message'] == 'Article already reported by this user.'


def test_duplicate_guest_article_report_is_rejected(article):
    client = APIClient()
    payload = {'reason': 'spam'}
    assert client.post(
        f'/api/v1/articles/{article.id}/report/',
        payload,
        format='json',
        HTTP_X_DEVICE_ID='guest-report-device',
    ).status_code == 201

    duplicate = client.post(
        f'/api/v1/articles/{article.id}/report/',
        payload,
        format='json',
        HTTP_X_DEVICE_ID='guest-report-device',
    )

    assert duplicate.status_code == 400
    assert duplicate.json()['errors']['message'] == 'Article already reported by this device.'


def test_guest_article_report_requires_device_id(article):
    response = APIClient().post(
        f'/api/v1/articles/{article.id}/report/',
        {'reason': 'spam'},
        format='json',
    )
    assert response.status_code == 400
    assert response.json()['errors']['details']['device_id'] == 'X-Device-ID is required for guest reports.'


def test_article_report_validates_reason(article, user):
    response = _client(user).post(
        f'/api/v1/articles/{article.id}/report/',
        {'reason': 'unknown'},
        format='json',
    )
    assert response.status_code == 400
    assert 'reason' in response.json()['errors']['details']


def test_admin_can_list_review_and_dismiss_article_reports(article, user, django_user_model):
    other = django_user_model.objects.create_user(
        email='article-reporter-two@example.com',
        password='StrongPass123!',
    )
    review_report = ArticleReport.objects.create(
        article=article,
        reporter=user,
        reason=ArticleReport.Reason.MISINFORMATION,
    )
    dismiss_report = ArticleReport.objects.create(
        article=article,
        reporter=other,
        reason=ArticleReport.Reason.SPAM,
    )
    guest_report = ArticleReport.objects.create(
        article=article,
        guest_actor_hash=ArticleReactionService.hash_guest_actor('admin-visible-device'),
        reason=ArticleReport.Reason.OTHER,
    )
    admin_user = django_user_model.objects.create_user(
        email='article-report-admin@example.com',
        password='StrongPass123!',
        is_admin=True,
        is_staff=True,
    )
    client = _client(admin_user)

    listed = client.get('/admin/api/articles/reports/?status=pending')
    reviewed = client.post(
        f'/admin/api/articles/reports/{review_report.id}/review/',
        {'notes': 'Confirmed.'},
        format='json',
    )
    dismissed = client.post(
        f'/admin/api/articles/reports/{dismiss_report.id}/dismiss/',
        {'notes': 'No issue.'},
        format='json',
    )

    assert listed.status_code == 200, listed.content
    assert len(listed.json()['data']) == 3
    assert any(item['reporter_display'].startswith('Guest device:') for item in listed.json()['data'])
    assert reviewed.status_code == 200, reviewed.content
    assert reviewed.json()['data']['status'] == ArticleReport.Status.REVIEWED
    assert dismissed.status_code == 200, dismissed.content
    assert dismissed.json()['data']['status'] == ArticleReport.Status.DISMISSED

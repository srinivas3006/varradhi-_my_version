import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.articles.models import Article, ArticleWorkflowLog
from apps.articles.services.editorial_service import EditorialService
from apps.articles.validators.workflow_validator import ArticleWorkflowTransitionError
from apps.categories.models import Category


@pytest.fixture
def category(db):
    return Category.objects.create(slug='editorial', name='Editorial')


@pytest.fixture
def author(db):
    return get_user_model().objects.create_user(
        email='editorial-author@example.com',
        password='pass12345',
        full_name='Editorial Author',
        is_contributor=True,
    )


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='editorial-admin@example.com',
        password='pass12345',
        full_name='Editorial Admin',
        is_admin=True,
        is_staff=True,
    )


def _article(category, author, status=Article.StatusChoice.DRAFT, slug='editorial-article'):
    return Article.objects.create(
        title='Editorial Article',
        slug=slug,
        summary='summary',
        content='content',
        category=category,
        author=author,
        status=status,
        language='en',
    )


def _client_for(user):
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


@pytest.mark.django_db
def test_workflow_transitions(category, author, admin_user):
    article = _article(category, author)

    EditorialService.submit_for_review(article, actor=author, notes='Ready.')
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.IN_REVIEW

    EditorialService.approve(article, actor=admin_user, notes='Approved.')
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.APPROVED


@pytest.mark.django_db
def test_invalid_transition(category, author):
    article = _article(category, author)

    with pytest.raises(ArticleWorkflowTransitionError):
        EditorialService.publish(article, actor=author)


@pytest.mark.django_db
def test_audit_logging(category, author, admin_user):
    article = _article(category, author)

    EditorialService.submit_for_review(article, actor=author, notes='Please review.')
    EditorialService.approve(article, actor=admin_user, notes='Clean copy.')

    logs = list(ArticleWorkflowLog.objects.filter(article=article).order_by('created_at'))
    assert len(logs) == 2
    assert logs[0].action == ArticleWorkflowLog.Action.SUBMIT_FOR_REVIEW
    assert logs[0].old_status == Article.StatusChoice.DRAFT
    assert logs[0].new_status == Article.StatusChoice.IN_REVIEW
    assert logs[1].actor == admin_user
    assert logs[1].notes == 'Clean copy.'


@pytest.mark.django_db
def test_queue_visibility(category, author, admin_user):
    _article(category, author, status=Article.StatusChoice.IN_REVIEW)
    _article(category, author, status=Article.StatusChoice.DRAFT, slug='draft-editorial')
    client = _client_for(admin_user)

    response = client.get('/api/v1/articles/editorial/queue/?status=in_review')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert len(data) == 1
    assert data[0]['status'] == Article.StatusChoice.IN_REVIEW
    assert data[0]['author_email'] == author.email


@pytest.mark.django_db
def test_queue_admin_access(category, author):
    _article(category, author, status=Article.StatusChoice.IN_REVIEW)
    client = _client_for(author)

    response = client.get('/api/v1/articles/editorial/queue/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_publish_flow(category, author, admin_user):
    article = _article(category, author)
    EditorialService.submit_for_review(article, actor=author)
    EditorialService.approve(article, actor=admin_user)

    EditorialService.publish(article, actor=admin_user, notes='Go live.')

    article.refresh_from_db()
    assert article.status == Article.StatusChoice.PUBLISHED
    assert article.published_at is not None
    assert ArticleWorkflowLog.objects.filter(
        article=article,
        action=ArticleWorkflowLog.Action.PUBLISH,
        old_status=Article.StatusChoice.APPROVED,
        new_status=Article.StatusChoice.PUBLISHED,
    ).exists()


@pytest.mark.django_db
def test_archive_flow(category, author, admin_user):
    article = _article(category, author, status=Article.StatusChoice.PUBLISHED)
    article.published_at = timezone.now()
    article.save(update_fields=['published_at', 'updated_at'])

    EditorialService.archive(article, actor=admin_user, notes='Outdated.')

    article.refresh_from_db()
    assert article.status == Article.StatusChoice.ARCHIVED
    assert ArticleWorkflowLog.objects.filter(
        article=article,
        action=ArticleWorkflowLog.Action.ARCHIVE,
        old_status=Article.StatusChoice.PUBLISHED,
        new_status=Article.StatusChoice.ARCHIVED,
    ).exists()

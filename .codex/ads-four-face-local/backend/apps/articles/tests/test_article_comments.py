import pytest
from django.contrib.admin.sites import AdminSite
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent
from apps.articles.admin import ArticleCommentAdmin, ArticleCommentReportAdmin
from apps.articles.models import Article, ArticleComment, ArticleCommentModerationLog, ArticleCommentReport
from apps.articles.services.comment_service import ArticleCommentService
from apps.categories.models import Category

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_cache(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    cache.clear()


@pytest.fixture
def category():
    return Category.objects.create(name='Comment Category', slug='comment-category', is_active=True)


@pytest.fixture
def article(category):
    return Article.objects.create(
        title='Comment Story',
        slug='comment-story',
        summary='Comment summary',
        content='Comment content',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
    )


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(email='comment-user@example.com', password='StrongPass123!')


@pytest.fixture
def other_user(django_user_model):
    return django_user_model.objects.create_user(email='comment-other@example.com', password='StrongPass123!')


@pytest.fixture
def admin_user(django_user_model):
    return django_user_model.objects.create_user(
        email='comment-admin@example.com',
        password='StrongPass123!',
        is_admin=True,
        is_staff=True,
        is_superuser=True,
    )


def _auth_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _list(article, user=None):
    client = _auth_client(user) if user else APIClient()
    return client.get(f'/api/v1/articles/{article.id}/comments/')


def _create(article, user, content='  Nice update 👍  ', parent_id=None):
    payload = {'content': content}
    if parent_id is not None:
        payload['parent_id'] = str(parent_id)
    return _auth_client(user).post(f'/api/v1/articles/{article.id}/comments/', payload, format='json')


def _publish(comment, admin_user):
    return ArticleCommentService.moderate(
        comment_id=comment.id,
        new_status=ArticleComment.Status.PUBLISHED,
        actor=admin_user,
        reason='approved in test',
    )


def test_database_rejects_missing_author(article):
    with pytest.raises(IntegrityError):
        ArticleComment.objects.create(article=article, content='No author')


def test_authenticated_user_can_create_pending_comment_and_author_can_see_it(article, user):
    response = _create(article, user)

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['content'] == 'Nice update 👍'
    assert data['status'] == ArticleComment.Status.PENDING
    assert data['visibility'] == 'author_only'
    assert data['author']['id'] == str(user.id)

    anonymous = _list(article)
    assert anonymous.status_code == 200
    assert anonymous.json()['data'] == []

    author_list = _list(article, user)
    assert author_list.status_code == 200
    assert author_list.json()['data'][0]['id'] == data['id']


def test_guest_cannot_create_comment(article):
    response = APIClient().post(
        f'/api/v1/articles/{article.id}/comments/',
        {'content': 'Guest comment'},
        format='json',
    )

    assert response.status_code in {401, 403}
    assert ArticleComment.objects.count() == 0


def test_empty_and_too_long_comments_are_rejected(article, user):
    empty = _create(article, user, content='     ')
    assert empty.status_code == 400

    too_long = _create(article, user, content='x' * 1001)
    assert too_long.status_code == 400


def test_unpublished_article_rejects_comments(category, user):
    draft = Article.objects.create(
        title='Draft Comment Story',
        slug='draft-comment-story',
        content='Draft',
        category=category,
        status=Article.StatusChoice.DRAFT,
        language='en',
    )

    response = _create(draft, user)

    assert response.status_code == 404


def test_moderation_publish_makes_comment_public_and_increments_counter(article, user, admin_user):
    response = _create(article, user, content='Publish me')
    comment = ArticleComment.objects.get(id=response.json()['data']['id'])

    published = _publish(comment, admin_user)

    article.refresh_from_db()
    assert published.status == ArticleComment.Status.PUBLISHED
    assert article.comment_count == 1
    public_list = _list(article)
    assert public_list.json()['data'][0]['content'] == 'Publish me'
    assert public_list.json()['data'][0]['visibility'] == 'public'
    assert 'moderation_reason' not in public_list.json()['data'][0]
    assert ArticleCommentModerationLog.objects.filter(comment=comment, to_status=ArticleComment.Status.PUBLISHED).exists()


def test_replies_are_one_level_only_and_counted(article, user, other_user, admin_user):
    parent_response = _create(article, user, content='Parent')
    parent = _publish(ArticleComment.objects.get(id=parent_response.json()['data']['id']), admin_user)

    reply_response = _create(article, other_user, content='Reply', parent_id=parent.id)
    assert reply_response.status_code == 201
    reply = _publish(ArticleComment.objects.get(id=reply_response.json()['data']['id']), admin_user)

    nested = _create(article, user, content='Nested', parent_id=reply.id)
    assert nested.status_code == 400

    article.refresh_from_db()
    assert article.comment_count == 2
    data = _list(article).json()['data']
    assert data[0]['content'] == 'Parent'
    assert data[0]['replies'][0]['content'] == 'Reply'


def test_author_editing_published_comment_moves_it_back_to_pending(article, user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Old').json()['data']['id']), admin_user)

    response = _auth_client(user).patch(
        f'/api/v1/articles/comments/{comment.id}/',
        {'content': 'Edited'},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert response.json()['data']['status'] == ArticleComment.Status.PENDING
    comment.refresh_from_db()
    article.refresh_from_db()
    assert comment.content == 'Edited'
    assert comment.edited_at is not None
    assert article.comment_count == 0


def test_non_owner_cannot_edit_or_delete_comment(article, user, other_user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Owner').json()['data']['id']), admin_user)
    client = _auth_client(other_user)

    edit = client.patch(f'/api/v1/articles/comments/{comment.id}/', {'content': 'Nope'}, format='json')
    delete = client.delete(f'/api/v1/articles/comments/{comment.id}/')

    assert edit.status_code == 403
    assert delete.status_code == 403


def test_delete_is_soft_idempotent_and_decrements_public_count(article, user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Delete me').json()['data']['id']), admin_user)
    client = _auth_client(user)

    first = client.delete(f'/api/v1/articles/comments/{comment.id}/')
    second = client.delete(f'/api/v1/articles/comments/{comment.id}/')

    assert first.status_code == 200
    assert second.status_code == 200
    comment.refresh_from_db()
    article.refresh_from_db()
    assert comment.status == ArticleComment.Status.DELETED
    assert comment.deleted_at is not None
    assert article.comment_count == 0


def test_deleted_parent_is_returned_as_tombstone_when_public_reply_exists(article, user, other_user, admin_user):
    parent = _publish(ArticleComment.objects.get(id=_create(article, user, content='Parent').json()['data']['id']), admin_user)
    reply = ArticleComment.objects.create(
        article=article,
        author=other_user,
        parent=parent,
        content='Still visible',
        status=ArticleComment.Status.PUBLISHED,
    )
    Article.objects.filter(id=article.id).update(comment_count=2)

    ArticleCommentService.delete_comment(comment_id=parent.id, actor=user)

    data = _list(article).json()['data']
    assert data[0]['status'] == ArticleComment.Status.DELETED
    assert data[0]['content'] == 'Comment deleted'
    assert data[0]['visibility'] == 'public_tombstone'
    assert data[0]['replies'][0]['id'] == str(reply.id)


def test_invalid_moderation_transition_is_rejected(article, user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Done').json()['data']['id']), admin_user)
    ArticleCommentService.delete_comment(comment_id=comment.id, actor=user)

    with pytest.raises(Exception):
        ArticleCommentService.moderate(
            comment_id=comment.id,
            new_status=ArticleComment.Status.PUBLISHED,
            actor=admin_user,
        )


def test_reporting_requires_auth_and_is_idempotent(article, user, other_user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Reportable').json()['data']['id']), admin_user)

    guest = APIClient().post(
        f'/api/v1/articles/comments/{comment.id}/report/',
        {'reason': ArticleCommentReport.Reason.SPAM},
        format='json',
    )
    assert guest.status_code in {401, 403}

    first = _auth_client(other_user).post(
        f'/api/v1/articles/comments/{comment.id}/report/',
        {'reason': ArticleCommentReport.Reason.SPAM, 'notes': 'Looks automated'},
        format='json',
    )
    second = _auth_client(other_user).post(
        f'/api/v1/articles/comments/{comment.id}/report/',
        {'reason': ArticleCommentReport.Reason.ABUSE},
        format='json',
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert ArticleCommentReport.objects.filter(comment=comment, reporter=other_user).count() == 1
    assert ArticleCommentReport.objects.get(comment=comment, reporter=other_user).reason == ArticleCommentReport.Reason.ABUSE


def test_author_cannot_report_own_comment(article, user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Mine').json()['data']['id']), admin_user)

    response = _auth_client(user).post(
        f'/api/v1/articles/comments/{comment.id}/report/',
        {'reason': ArticleCommentReport.Reason.SPAM},
        format='json',
    )

    assert response.status_code == 400


def test_reconcile_article_comment_counts_command_repairs_drift(article, user, other_user, admin_user):
    first = _publish(ArticleComment.objects.get(id=_create(article, user, content='One').json()['data']['id']), admin_user)
    _publish(ArticleComment.objects.get(id=_create(article, other_user, content='Two', parent_id=first.id).json()['data']['id']), admin_user)
    Article.objects.filter(id=article.id).update(comment_count=99)

    call_command('reconcile_article_comment_counts', article_id=str(article.id))

    article.refresh_from_db()
    assert article.comment_count == 2


def test_comment_creation_emits_analytics_after_commit(article, user, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        response = _create(article, user, content='Analytics comment')

    assert response.status_code == 201
    assert AnalyticsEvent.objects.filter(event_type=AnalyticsEvent.EventType.COMMENT_CREATED).exists()


def test_comment_list_query_count_is_bounded(article, user, other_user, admin_user):
    parent = _publish(ArticleComment.objects.get(id=_create(article, user, content='Parent').json()['data']['id']), admin_user)
    for index in range(5):
        ArticleComment.objects.create(
            article=article,
            author=other_user,
            parent=parent,
            content=f'Reply {index}',
            status=ArticleComment.Status.PUBLISHED,
        )
    Article.objects.filter(id=article.id).update(comment_count=6)

    with CaptureQueriesContext(connection) as captured:
        response = _list(article)

    assert response.status_code == 200
    assert len(captured) <= 8


def test_admin_comment_api_can_list_and_publish(article, user, admin_user):
    comment = ArticleComment.objects.get(id=_create(article, user, content='Admin action').json()['data']['id'])
    client = _auth_client(admin_user)

    listing = client.get('/admin/api/articles/comments/')
    publish = client.post(f'/admin/api/articles/comments/{comment.id}/publish/', {'reason': 'ok'}, format='json')

    assert listing.status_code == 200
    assert publish.status_code == 200, publish.content
    assert publish.json()['data']['status'] == ArticleComment.Status.PUBLISHED


def _comment_admin_request(admin_user):
    request = RequestFactory().get('/admin/articles/articlecomment/')
    request.user = admin_user
    return request


def _comment_model_admin():
    model_admin = ArticleCommentAdmin(ArticleComment, AdminSite())
    model_admin.message_user = lambda *args, **kwargs: None
    return model_admin


def _comment_report_model_admin():
    return ArticleCommentReportAdmin(ArticleCommentReport, AdminSite())


def test_django_admin_comment_hard_delete_permission_is_superuser_only(admin_user, django_user_model):
    model_admin = _comment_model_admin()
    superuser_request = _comment_admin_request(admin_user)
    staff_user = django_user_model.objects.create_user(
        email='comment-staff-admin@example.com',
        password='pass12345',
        full_name='Comment Staff Admin',
        is_staff=True,
        is_admin=True,
    )
    staff_request = _comment_admin_request(staff_user)

    assert model_admin.has_delete_permission(superuser_request) is True
    assert 'delete_selected' in model_admin.get_actions(superuser_request)
    assert model_admin.has_delete_permission(staff_request) is False
    assert 'delete_selected' not in model_admin.get_actions(staff_request)


def test_django_admin_comment_report_manual_add_is_disabled(admin_user):
    model_admin = _comment_report_model_admin()
    request = _comment_admin_request(admin_user)

    assert model_admin.has_add_permission(request) is False


def test_django_admin_remove_action_uses_service_for_published_comment(article, user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Admin remove').json()['data']['id']), admin_user)
    article.refresh_from_db()
    assert article.comment_count == 1

    _comment_model_admin().remove_selected(
        _comment_admin_request(admin_user),
        ArticleComment.objects.filter(id=comment.id),
    )

    comment.refresh_from_db()
    article.refresh_from_db()
    assert ArticleComment.objects.filter(id=comment.id).exists()
    assert comment.status == ArticleComment.Status.DELETED
    assert comment.deleted_at is not None
    assert comment.deleted_by == admin_user
    assert article.comment_count == 0
    assert ArticleCommentModerationLog.objects.filter(
        comment=comment,
        from_status=ArticleComment.Status.PUBLISHED,
        to_status=ArticleComment.Status.DELETED,
    ).exists()


def test_django_admin_remove_action_keeps_pending_comment_count_unchanged(article, user, admin_user):
    comment = ArticleComment.objects.get(id=_create(article, user, content='Pending remove').json()['data']['id'])
    assert Article.objects.get(id=article.id).comment_count == 0

    _comment_model_admin().remove_selected(
        _comment_admin_request(admin_user),
        ArticleComment.objects.filter(id=comment.id),
    )

    comment.refresh_from_db()
    article.refresh_from_db()
    assert comment.status == ArticleComment.Status.DELETED
    assert comment.deleted_at is not None
    assert article.comment_count == 0
    assert ArticleCommentModerationLog.objects.filter(
        comment=comment,
        from_status=ArticleComment.Status.PENDING,
        to_status=ArticleComment.Status.DELETED,
    ).exists()


def test_django_admin_remove_action_preserves_tombstone_and_replies(article, user, other_user, admin_user):
    parent = _publish(ArticleComment.objects.get(id=_create(article, user, content='Original parent text').json()['data']['id']), admin_user)
    reply_a = _publish(ArticleComment.objects.get(id=_create(article, other_user, content='Reply A', parent_id=parent.id).json()['data']['id']), admin_user)
    reply_b = _publish(ArticleComment.objects.get(id=_create(article, other_user, content='Reply B', parent_id=parent.id).json()['data']['id']), admin_user)
    assert Article.objects.get(id=article.id).comment_count == 3

    _comment_model_admin().remove_selected(
        _comment_admin_request(admin_user),
        ArticleComment.objects.filter(id=parent.id),
    )

    parent.refresh_from_db()
    article.refresh_from_db()
    response = _list(article)
    tombstone = next(item for item in response.json()['data'] if item['id'] == str(parent.id))

    assert parent.status == ArticleComment.Status.DELETED
    assert ArticleComment.objects.filter(id__in=[reply_a.id, reply_b.id]).count() == 2
    assert article.comment_count == 2
    assert tombstone['content'] == 'Comment deleted'
    assert tombstone['author']['id'] is None
    assert [reply['content'] for reply in tombstone['replies']] == ['Reply A', 'Reply B']
    assert 'Original parent text' not in str(tombstone)


def test_django_admin_remove_action_is_idempotent_for_deleted_comment(article, user, admin_user):
    comment = _publish(ArticleComment.objects.get(id=_create(article, user, content='Repeat remove').json()['data']['id']), admin_user)
    model_admin = _comment_model_admin()
    request = _comment_admin_request(admin_user)

    model_admin.remove_selected(request, ArticleComment.objects.filter(id=comment.id))
    model_admin.remove_selected(request, ArticleComment.objects.filter(id=comment.id))

    comment.refresh_from_db()
    article.refresh_from_db()
    assert comment.status == ArticleComment.Status.DELETED
    assert article.comment_count == 0
    assert ArticleCommentModerationLog.objects.filter(
        comment=comment,
        to_status=ArticleComment.Status.DELETED,
    ).count() == 1

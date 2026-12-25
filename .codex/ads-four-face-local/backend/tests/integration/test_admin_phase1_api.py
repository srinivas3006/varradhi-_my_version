import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.articles.models import Article, ArticleComment, ArticleWorkflowLog, LiveNews
from apps.ads.models import AdBanner, AdvertisementBooking
from apps.categories.models import Category
from apps.cms.models import CMSPage
from apps.notifications.models import Notification
from apps.polls.models import Poll
from apps.posters.models import Poster
from apps.search.models import SearchLog
from apps.ugc.models import ModerationLog, UserNewsSubmission


User = get_user_model()


def _client_for(user):
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def _payload(response):
    body = response.json()
    return body.get('data', body)


@pytest.fixture
def admin_user(db):
    return User.objects.create_user(
        email='phase1-admin@example.com',
        password='pass12345',
        full_name='Phase One Admin',
        is_admin=True,
        is_staff=True,
    )


@pytest.fixture
def regular_user(db):
    return User.objects.create_user(
        email='phase1-user@example.com',
        password='pass12345',
        full_name='Phase One User',
        is_admin=False,
        is_staff=False,
    )


@pytest.fixture
def category(db):
    return Category.objects.create(slug='admin-phase-one', name='Admin Phase One')


def _article(category, author, status=Article.StatusChoice.IN_REVIEW, slug='phase-one-article'):
    return Article.objects.create(
        title='Phase One Article',
        slug=slug,
        summary='Admin API summary',
        content='Admin API content',
        category=category,
        author=author,
        status=status,
        language='en',
    )


def _submission(user, status=UserNewsSubmission.Status.PENDING_REVIEW):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title='Phase One UGC',
        description='UGC moderation candidate.',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        district='Hyderabad',
        state='Telangana',
        mobile_verified=True,
        status=status,
    )


@pytest.mark.django_db
def test_admin_dashboard_requires_admin(regular_user):
    response = _client_for(regular_user).get('/admin/api/dashboard/summary/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_admin_dashboard_summary_counts(admin_user, regular_user, category):
    _article(category, admin_user, status=Article.StatusChoice.IN_REVIEW)
    _submission(regular_user, status=UserNewsSubmission.Status.FLAGGED)
    LiveNews.objects.create(
        title='Live',
        youtube_url='https://youtube.com/watch?v=phase1abcde1',
        youtube_video_id='phase1abcde1',
        is_active=True,
    )
    Notification.objects.create(
        title='Notice',
        body='Body',
        target_type=Notification.TargetType.ALL,
        status=Notification.StatusChoice.SENT,
        created_by=admin_user,
    )
    AdBanner.objects.create(title='Ad', image_url='https://cdn.varadhi.example.com/ad.jpg', is_active=True)
    AdvertisementBooking.objects.create(
        advertiser_name='Ravi',
        phone='9876543210',
        business_name='Ravi Mobiles',
        ad_type='main',
        duration_days=7,
        quoted_price='5000.00',
        status=AdvertisementBooking.Status.PENDING,
    )
    SearchLog.objects.create(keyword='suryapet', result_count=2)
    Poster.objects.create(title='Quote', category='daily_quote', image_url='https://cdn.varadhi.example.com/p.jpg')
    Poll.objects.create(question='Question?', option_a='Yes', option_b='No')
    CMSPage.objects.create(title='About', slug='about', content='About VARADHI', is_active=True)

    response = _client_for(admin_user).get('/admin/api/dashboard/summary/')

    assert response.status_code == 200, response.content
    data = _payload(response)
    assert data['users']['total'] == 2
    assert data['articles']['by_status'][Article.StatusChoice.IN_REVIEW] == 1
    assert data['workflow'][Article.StatusChoice.IN_REVIEW] == 1
    assert data['ugc']['by_status'][UserNewsSubmission.Status.FLAGGED] == 1
    assert data['ugc']['pending'] == 1
    assert data['live_news']['active'] == 1
    assert data['notifications']['sent'] == 1
    assert data['ads']['active'] == 1
    assert data['ads']['pending_bookings'] == 1
    assert data['search']['total'] == 1
    assert data['search']['top_terms'][0]['keyword'] == 'suryapet'
    assert data['content']['posters'] == 1
    assert data['content']['polls'] == 1
    assert data['content']['cms_pages'] == 1


@pytest.mark.django_db
def test_admin_article_list_filters_by_category(admin_user, category):
    other_category = Category.objects.create(slug='admin-phase-one-other', name='Admin Phase One Other')
    matching = _article(category, admin_user, status=Article.StatusChoice.PUBLISHED, slug='matching-category-article')
    _article(other_category, admin_user, status=Article.StatusChoice.PUBLISHED, slug='other-category-article')
    client = _client_for(admin_user)

    response = client.get(f'/admin/api/articles/?category={category.id}&page_size=20')

    assert response.status_code == 200, response.content
    items = _payload(response)
    assert [item['id'] for item in items] == [str(matching.id)]


@pytest.mark.django_db
def test_admin_article_list_rejects_invalid_category_filter(admin_user):
    response = _client_for(admin_user).get('/admin/api/articles/?category=bad-category')

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'category must be a valid UUID.'
    assert response.json()['errors']['details']['detail'] == 'category must be a valid UUID.'


@pytest.mark.django_db
def test_admin_article_workflow_actions(admin_user, category):
    article = _article(category, admin_user, status=Article.StatusChoice.IN_REVIEW)
    client = _client_for(admin_user)

    approve = client.post(f'/admin/api/articles/{article.id}/approve/', {'notes': 'Approved.'}, format='json')
    assert approve.status_code == 200, approve.content
    assert _payload(approve)['status'] == Article.StatusChoice.APPROVED

    publish = client.post(f'/admin/api/articles/{article.id}/publish/', {'notes': 'Publish.'}, format='json')
    assert publish.status_code == 200, publish.content
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.PUBLISHED
    assert article.published_at is not None
    assert ArticleWorkflowLog.objects.filter(
        article=article,
        action=ArticleWorkflowLog.Action.PUBLISH,
        actor=admin_user,
    ).exists()


@pytest.mark.django_db
def test_admin_article_submit_for_review_action(admin_user, category):
    article = _article(category, admin_user, status=Article.StatusChoice.DRAFT)
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/articles/{article.id}/submit-for-review/',
        {'notes': 'Ready for editor.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.IN_REVIEW
    assert _payload(response)['status'] == Article.StatusChoice.IN_REVIEW
    assert ArticleWorkflowLog.objects.filter(
        article=article,
        action=ArticleWorkflowLog.Action.SUBMIT_FOR_REVIEW,
        actor=admin_user,
    ).exists()


@pytest.mark.django_db
def test_admin_article_publish_action_allows_draft_like_django_admin(admin_user, category):
    article = _article(category, admin_user, status=Article.StatusChoice.DRAFT)
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/articles/{article.id}/publish/',
        {'notes': 'Publish directly from admin panel.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.PUBLISHED
    assert article.published_at is not None
    assert _payload(response)['status'] == Article.StatusChoice.PUBLISHED
    assert ArticleWorkflowLog.objects.filter(
        article=article,
        action=ArticleWorkflowLog.Action.PUBLISH,
        old_status=Article.StatusChoice.DRAFT,
        actor=admin_user,
    ).exists()


@pytest.mark.django_db
def test_admin_article_restore_action_allows_archived_to_published(admin_user, category):
    article = _article(category, admin_user, status=Article.StatusChoice.ARCHIVED)
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/articles/{article.id}/restore/',
        {'notes': 'Restore from archive.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.PUBLISHED
    assert article.published_at is not None
    assert article.scheduled_at is None
    assert _payload(response)['status'] == Article.StatusChoice.PUBLISHED
    assert ArticleWorkflowLog.objects.filter(
        article=article,
        action=ArticleWorkflowLog.Action.PUBLISH,
        old_status=Article.StatusChoice.ARCHIVED,
        new_status=Article.StatusChoice.PUBLISHED,
        actor=admin_user,
    ).exists()


@pytest.mark.django_db
def test_admin_article_restore_action_rejects_non_archived_article(admin_user, category):
    article = _article(category, admin_user, status=Article.StatusChoice.APPROVED)
    client = _client_for(admin_user)

    response = client.post(f'/admin/api/articles/{article.id}/restore/', {}, format='json')

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'Only archived articles can be restored.'
    article.refresh_from_db()
    assert article.status == Article.StatusChoice.APPROVED


@pytest.mark.django_db
def test_admin_article_patch_and_detail(admin_user, category):
    article = _article(category, admin_user)
    client = _client_for(admin_user)

    patch = client.patch(f'/admin/api/articles/{article.id}/', {'summary': 'Updated summary'}, format='json')
    assert patch.status_code == 200, patch.content
    assert _payload(patch)['summary'] == 'Updated summary'

    detail = client.get(f'/admin/api/articles/{article.id}/')
    assert detail.status_code == 200, detail.content
    assert _payload(detail)['summary'] == 'Updated summary'


@pytest.mark.django_db
def test_admin_article_comment_remove_action(admin_user, regular_user, category):
    article = _article(
        category,
        admin_user,
        status=Article.StatusChoice.PUBLISHED,
        slug='published-comment-remove-article',
    )
    article.published_at = timezone.now()
    article.comment_count = 1
    article.save(update_fields=['published_at', 'comment_count', 'updated_at'])
    comment = ArticleComment.objects.create(
        article=article,
        author=regular_user,
        content='Remove from admin API',
        status=ArticleComment.Status.PUBLISHED,
    )
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/articles/comments/{comment.id}/remove/',
        {'reason': 'Removed by moderator.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    comment.refresh_from_db()
    article.refresh_from_db()
    assert comment.status == ArticleComment.Status.DELETED
    assert comment.deleted_at is not None
    assert comment.deleted_by == admin_user
    assert article.comment_count == 0
    assert _payload(response)['status'] == ArticleComment.Status.DELETED


@pytest.mark.django_db
def test_admin_ugc_moderation_actions(admin_user, regular_user):
    submission = _submission(regular_user)
    client = _client_for(admin_user)

    flag = client.post(f'/admin/api/ugc/submissions/{submission.id}/flag/', {'notes': 'Verify source.'}, format='json')
    assert flag.status_code == 200, flag.content
    assert _payload(flag)['status'] == UserNewsSubmission.Status.FLAGGED

    reject = client.post(f'/admin/api/ugc/submissions/{submission.id}/reject/', {'notes': 'Rejected.'}, format='json')
    assert reject.status_code == 200, reject.content
    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.REJECTED
    assert ModerationLog.objects.filter(
        submission=submission,
        action=ModerationLog.Action.REJECT,
        admin_user=admin_user,
    ).exists()


@pytest.mark.django_db
def test_admin_ugc_queue_and_detail(admin_user, regular_user):
    submission = _submission(regular_user)
    client = _client_for(admin_user)

    queue = client.get('/admin/api/ugc/queue/?status=PENDING_REVIEW')
    assert queue.status_code == 200, queue.content
    queue_data = _payload(queue)
    results = queue_data.get('results', queue_data) if isinstance(queue_data, dict) else queue_data
    assert str(submission.id) in {item['id'] for item in results}

    detail = client.get(f'/admin/api/ugc/submissions/{submission.id}/')
    assert detail.status_code == 200, detail.content
    assert _payload(detail)['user_email'] == regular_user.email


@pytest.mark.django_db
def test_admin_user_activation_and_deactivation(admin_user, regular_user):
    client = _client_for(admin_user)

    deactivate = client.post(f'/admin/api/users/{regular_user.id}/deactivate/')
    assert deactivate.status_code == 200, deactivate.content
    regular_user.refresh_from_db()
    assert regular_user.is_active is False
    assert _payload(deactivate)['is_active'] is False

    activate = client.post(f'/admin/api/users/{regular_user.id}/activate/')
    assert activate.status_code == 200, activate.content
    regular_user.refresh_from_db()
    assert regular_user.is_active is True


@pytest.mark.django_db
def test_admin_cannot_deactivate_self(admin_user):
    response = _client_for(admin_user).post(f'/admin/api/users/{admin_user.id}/deactivate/')

    assert response.status_code == 400, response.content
    admin_user.refresh_from_db()
    assert admin_user.is_active is True

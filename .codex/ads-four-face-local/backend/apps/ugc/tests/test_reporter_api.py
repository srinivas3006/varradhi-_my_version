import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import ModerationLog, UGCUserProfile, UserNewsSubmission, UserNewsSubmissionMedia


def _client_for(user):
    client = APIClient()
    token = AccessToken.for_user(user)
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def _user(email):
    return get_user_model().objects.create_user(
        email=email,
        password='pass12345',
        full_name='Reporter User',
    )


def _submission(user, title, status=UserNewsSubmission.Status.PENDING_REVIEW):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description=f'{title} description',
        category='civic',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        village='Kesaram',
        subdistrict='Mothey',
        district='Suryapet',
        state='Telangana',
        country='India',
        status=status,
        mobile_verified=True,
    )


@pytest.mark.django_db
def test_guest_cannot_access_reporter_dashboard():
    response = APIClient().get('/api/v1/ugc/reporter/dashboard/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_logged_in_user_sees_dashboard_counts_and_profile():
    user = _user('reporter@example.com')
    other_user = _user('other-reporter@example.com')
    UGCUserProfile.objects.create(
        user=user,
        trust_score=42,
        reporter_level=UGCUserProfile.ReporterLevel.TRUSTED_REPORTER,
        verified_mobile='9014066807',
        mobile_verified_at=timezone.now(),
    )
    _submission(user, 'Pending item', UserNewsSubmission.Status.PENDING)
    _submission(user, 'Pending review item', UserNewsSubmission.Status.PENDING_REVIEW)
    _submission(user, 'Flagged item', UserNewsSubmission.Status.FLAGGED)
    _submission(user, 'Approved item', UserNewsSubmission.Status.APPROVED)
    _submission(user, 'Rejected item', UserNewsSubmission.Status.REJECTED)
    _submission(other_user, 'Other approved item', UserNewsSubmission.Status.APPROVED)

    response = _client_for(user).get('/api/v1/ugc/reporter/dashboard/')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['total_submissions'] == 5
    assert data['pending_count'] == 3
    assert data['approved_count'] == 1
    assert data['published_count'] == 1
    assert data['rejected_count'] == 1
    assert data['trust_score'] == 42
    assert data['reporter_level'] == UGCUserProfile.ReporterLevel.TRUSTED_REPORTER
    assert data['verified_mobile'] == '9014066807'
    assert data['mobile_verified'] is True
    assert len(data['recent_submissions']) == 5
    assert 'Other approved item' not in {item['title'] for item in data['recent_submissions']}


@pytest.mark.django_db
def test_reporter_dashboard_returns_unverified_mobile_state():
    user = _user('unverified-dashboard@example.com')

    response = _client_for(user).get('/api/v1/ugc/reporter/dashboard/')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['verified_mobile'] is None
    assert data['mobile_verified'] is False


@pytest.mark.django_db
def test_reporter_submissions_return_own_submissions_only():
    user = _user('own-submissions@example.com')
    other_user = _user('other-submissions@example.com')
    _submission(user, 'Own item', UserNewsSubmission.Status.APPROVED)
    _submission(other_user, 'Other item', UserNewsSubmission.Status.APPROVED)

    response = _client_for(user).get('/api/v1/ugc/reporter/submissions/')

    assert response.status_code == 200, response.content
    titles = [item['title'] for item in response.json()['data']]
    assert titles == ['Own item']


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('status_filter', 'expected_titles'),
    [
        ('pending', {'Pending item', 'Pending review item', 'Under review item', 'Flagged item'}),
        ('approved', {'Approved item'}),
        ('published', {'Approved item'}),
        ('rejected', {'Rejected item'}),
    ],
)
def test_reporter_submissions_status_filtering(status_filter, expected_titles):
    user = _user(f'{status_filter}-filter@example.com')
    _submission(user, 'Pending item', UserNewsSubmission.Status.PENDING)
    _submission(user, 'Pending review item', UserNewsSubmission.Status.PENDING_REVIEW)
    _submission(user, 'Under review item', UserNewsSubmission.Status.UNDER_REVIEW)
    _submission(user, 'Flagged item', UserNewsSubmission.Status.FLAGGED)
    _submission(user, 'Approved item', UserNewsSubmission.Status.APPROVED)
    _submission(user, 'Rejected item', UserNewsSubmission.Status.REJECTED)

    response = _client_for(user).get(f'/api/v1/ugc/reporter/submissions/?status={status_filter}')

    assert response.status_code == 200, response.content
    assert {item['title'] for item in response.json()['data']} == expected_titles


@pytest.mark.django_db
def test_reporter_submissions_reject_invalid_status_filter():
    user = _user('invalid-filter@example.com')

    response = _client_for(user).get('/api/v1/ugc/reporter/submissions/?status=unknown')

    assert response.status_code == 400
    assert response.json()['errors']['message'] == 'Invalid status filter.'


@pytest.mark.django_db
def test_reporter_submissions_cursor_pagination():
    user = _user('pagination@example.com')
    _submission(user, 'First item', UserNewsSubmission.Status.APPROVED)
    _submission(user, 'Second item', UserNewsSubmission.Status.APPROVED)

    response = _client_for(user).get('/api/v1/ugc/reporter/submissions/?page_size=1')

    assert response.status_code == 200, response.content
    body = response.json()
    assert len(body['data']) == 1
    assert 'next' in body['meta']
    assert 'previous' in body['meta']


@pytest.mark.django_db
def test_reporter_can_get_own_submission_status_detail():
    user = _user('status-detail@example.com')
    submission = _submission(user, 'Tracked item', UserNewsSubmission.Status.PENDING_REVIEW)
    media = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.varadhi.example.com/ugc/image.jpg',
        sort_order=0,
        is_primary=True,
    )
    ModerationLog.objects.create(
        submission=submission,
        action=ModerationLog.Action.SUBMIT_FOR_REVIEW,
        old_status=UserNewsSubmission.Status.PENDING,
        new_status=UserNewsSubmission.Status.PENDING_REVIEW,
    )

    response = _client_for(user).get(f'/api/v1/ugc/reporter/submissions/{submission.id}/status/')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['id'] == str(submission.id)
    assert data['reporter_status'] == 'pending'
    assert data['status_label'] == 'Pending Review'
    assert data['next_action'] == 'wait_editor_review'
    assert data['can_upload_media'] is True
    assert data['media_items'][0]['id'] == str(media.id)
    assert data['moderation_timeline'][0]['action'] == ModerationLog.Action.SUBMIT_FOR_REVIEW


@pytest.mark.django_db
def test_reporter_submission_status_hides_other_users_submission():
    user = _user('status-owner@example.com')
    other_user = _user('status-other@example.com')
    other_submission = _submission(other_user, 'Other tracked item', UserNewsSubmission.Status.PENDING_REVIEW)

    response = _client_for(user).get(f'/api/v1/ugc/reporter/submissions/{other_submission.id}/status/')

    assert response.status_code == 404
    assert response.json()['errors']['message'] == 'Submission not found.'


@pytest.mark.django_db
def test_reporter_can_get_own_non_public_submission_from_detail_endpoint():
    user = _user('owner-detail@example.com')
    submission = _submission(user, 'Pending owner item', UserNewsSubmission.Status.REJECTED)

    response = _client_for(user).get(f'/api/v1/ugc/{submission.id}/')

    assert response.status_code == 200, response.content
    assert response.json()['data']['id'] == str(submission.id)


@pytest.mark.django_db
def test_other_user_cannot_get_non_public_submission_from_detail_endpoint():
    owner = _user('private-owner@example.com')
    other = _user('private-other@example.com')
    submission = _submission(owner, 'Private item', UserNewsSubmission.Status.REJECTED)

    response = _client_for(other).get(f'/api/v1/ugc/{submission.id}/')

    assert response.status_code == 404


@pytest.mark.django_db
def test_reporter_submission_status_for_rejected_item_exposes_review_note():
    user = _user('status-rejected@example.com')
    submission = _submission(user, 'Rejected tracked item', UserNewsSubmission.Status.REJECTED)
    submission.admin_notes = 'Rejected because the image is unclear.'
    submission.save(update_fields=['admin_notes', 'updated_at'])

    response = _client_for(user).get(f'/api/v1/ugc/reporter/submissions/{submission.id}/status/')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['reporter_status'] == 'rejected'
    assert data['review_note'] == 'Rejected because the image is unclear.'
    assert data['next_action'] == 'create_new_submission'
    assert data['can_resubmit'] is False

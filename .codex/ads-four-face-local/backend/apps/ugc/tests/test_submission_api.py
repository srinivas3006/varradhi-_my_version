from datetime import timedelta

import pytest
from django.core import mail
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import UGCUserProfile, UserNewsSubmission, UserOTP
from apps.ugc.tasks import send_ugc_review_alert_email_task


def _payload(mobile='9876543210'):
    return {
        'mobile': mobile,
        'title': 'Road damage near market',
        'description': 'A large pothole is blocking traffic near the main market.',
        'category': 'civic',
        'content_type': 'TEXT',
        'media_url': '',
        'thumbnail_url': '',
        'location_lat': '17.385044',
        'location_lon': '78.486671',
        'village': 'Hyderabad',
        'subdistrict': 'Nampally',
        'district': 'Hyderabad',
        'state': 'Telangana',
        'country': 'India',
    }


@pytest.fixture
def authenticated_client(db):
    user = get_user_model().objects.create_user(
        email='ugc-user@example.com',
        password='pass12345',
        full_name='UGC User',
    )
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client, user


@pytest.mark.django_db
def test_submission_create_success(authenticated_client):
    client, user = authenticated_client
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code='123456',
        verified=True,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    response = client.post('/api/v1/ugc/submit/', _payload(), format='json')

    assert response.status_code == 201, response.content
    body = response.json()
    data = body['data']
    assert data['status'] == UserNewsSubmission.Status.PENDING_REVIEW
    assert data['source_type'] == UserNewsSubmission.SourceType.USER_UPLOAD
    assert data['mobile_verified'] is True
    submission = UserNewsSubmission.objects.get(user=user)
    assert submission.title == 'Road damage near market'
    assert submission.mobile == '9876543210'
    assert submission.language == user.preferred_language
    assert data['language'] == user.preferred_language
    profile = UGCUserProfile.objects.get(user=user)
    assert profile.verified_mobile == '9876543210'


@pytest.mark.django_db
def test_submission_schedules_admin_review_email(authenticated_client, settings, monkeypatch, django_capture_on_commit_callbacks):
    client, user = authenticated_client
    settings.UGC_REVIEW_EMAIL_ENABLED = True
    settings.UGC_REVIEW_ALERT_EMAILS = ['desk@example.com']
    queued = []
    monkeypatch.setattr(
        'apps.ugc.tasks.send_ugc_review_alert_email_task.delay',
        lambda submission_id: queued.append(submission_id),
    )
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code='123456',
        verified=True,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post('/api/v1/ugc/submit/', _payload(), format='json')

    assert response.status_code == 201, response.content
    submission = UserNewsSubmission.objects.get(user=user)
    assert queued == [str(submission.id)]


@pytest.mark.django_db
def test_submission_continues_when_review_email_enqueue_fails(authenticated_client, settings, monkeypatch, django_capture_on_commit_callbacks):
    client, user = authenticated_client
    settings.UGC_REVIEW_EMAIL_ENABLED = True
    settings.UGC_REVIEW_ALERT_EMAILS = ['desk@example.com']
    monkeypatch.setattr(
        'apps.ugc.tasks.send_ugc_review_alert_email_task.delay',
        lambda submission_id: (_ for _ in ()).throw(RuntimeError('broker down')),
    )
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code='123456',
        verified=True,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post('/api/v1/ugc/submit/', _payload(), format='json')

    assert response.status_code == 201, response.content
    assert UserNewsSubmission.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_review_email_task_sends_submission_details(authenticated_client, settings):
    _client, user = authenticated_client
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.DEFAULT_FROM_EMAIL = 'noreply@example.com'
    settings.UGC_REVIEW_EMAIL_ENABLED = True
    settings.UGC_REVIEW_ALERT_EMAILS = ['desk@example.com']
    settings.UGC_ADMIN_REVIEW_BASE_URL = 'https://admin.example.com/incite/ugc'
    submission = UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title='Road damage near market',
        description='A large pothole is blocking traffic.',
        category='civic',
        content_type=UserNewsSubmission.ContentType.TEXT,
        language='te',
        location_lat='17.385044',
        location_lon='78.486671',
        village='Hyderabad',
        subdistrict='Nampally',
        district='Hyderabad',
        state='Telangana',
        country='India',
        mobile_verified=True,
        status=UserNewsSubmission.Status.PENDING_REVIEW,
    )

    result = send_ugc_review_alert_email_task(str(submission.id))

    assert result['sent'] is True
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ['desk@example.com']
    assert 'Vaaradhi review needed' in message.subject
    assert str(submission.id) in message.body
    assert 'https://admin.example.com/incite/ugc?submission_id=' in message.body
    assert 'Review Submission' in message.alternatives[0][0]
    assert 'Publisher: Vaaradhi Telugu News' in message.alternatives[0][0]


@pytest.mark.django_db
def test_submission_requires_authentication(client):
    client = APIClient()
    response = client.post('/api/v1/ugc/submit/', _payload(), format='json')

    assert response.status_code in {401, 403}
    assert UserNewsSubmission.objects.count() == 0


@pytest.mark.django_db
def test_submission_requires_verified_mobile(authenticated_client):
    client, _user = authenticated_client

    response = client.post('/api/v1/ugc/submit/', _payload(), format='json')

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'Mobile number is not verified.'
    assert UserNewsSubmission.objects.count() == 0


@pytest.mark.django_db
def test_submission_mobile_must_match_bound_verified_mobile(authenticated_client):
    client, user = authenticated_client
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code='123456',
        verified=True,
        expires_at=timezone.now(),
    )
    UserOTP.objects.create(
        mobile='9876543211',
        otp_code='654321',
        verified=True,
        expires_at=timezone.now(),
    )

    first = client.post('/api/v1/ugc/submit/', _payload(mobile='9876543210'), format='json')
    second_payload = _payload(mobile='9876543211')
    second_payload['title'] = 'Different verified number'
    second = client.post('/api/v1/ugc/submit/', second_payload, format='json')

    assert first.status_code == 201, first.content
    assert second.status_code == 400, second.content
    assert second.json()['errors']['message'] == 'Submitted mobile does not match verified mobile.'
    assert UGCUserProfile.objects.get(user=user).verified_mobile == '9876543210'


@pytest.mark.django_db
def test_submission_reuses_bound_verified_mobile_without_new_otp(authenticated_client):
    client, user = authenticated_client
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code='123456',
        verified=True,
        expires_at=timezone.now(),
    )

    first = client.post('/api/v1/ugc/submit/', _payload(mobile='9876543210'), format='json')
    assert first.status_code == 201, first.content

    UserOTP.objects.filter(mobile='9876543210').delete()
    second_payload = _payload(mobile='9876543210')
    second_payload['title'] = 'Second report after mobile was verified'
    second = client.post('/api/v1/ugc/submit/', second_payload, format='json')

    assert second.status_code == 201, second.content
    assert UserNewsSubmission.objects.filter(user=user, mobile='9876543210').count() == 2

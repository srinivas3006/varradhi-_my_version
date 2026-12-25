from datetime import timedelta
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import UserNewsSubmission, UserNewsSubmissionMedia, UserOTP
from apps.ugc.services.rate_limit_service import RateLimitService
from apps.ugc.validators.media_validator import validate_uploaded_media


def _jpeg_upload(name='photo.jpg', content_type='image/jpeg'):
    from PIL import Image

    buffer = BytesIO()
    Image.new('RGB', (1, 1), color='white').save(buffer, format='JPEG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)


@pytest.fixture
def authenticated_client(db):
    user = get_user_model().objects.create_user(
        email='ugc-media@example.com',
        password='pass12345',
        full_name='UGC Media User',
    )
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client, user


@pytest.fixture
def verified_submission(authenticated_client):
    _client, user = authenticated_client
    mobile = '9876543210'
    UserOTP.objects.create(
        mobile=mobile,
        otp_code='123456',
        verified=True,
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    submission = UserNewsSubmission.objects.create(
        user=user,
        mobile=mobile,
        title='Water logging',
        description='Water logging after heavy rain.',
        content_type=UserNewsSubmission.ContentType.IMAGE,
        location_lat='17.385044',
        location_lon='78.486671',
        district='Hyderabad',
        state='Telangana',
        country='India',
        mobile_verified=True,
    )
    return submission


@pytest.mark.django_db
def test_media_validation_success(settings):
    settings.ALLOWED_TYPES = ['image/jpeg']
    upload = _jpeg_upload()

    result = validate_uploaded_media(upload, UserNewsSubmission.MediaType.IMAGE)

    assert result.valid is True
    assert result.status == UserNewsSubmission.ValidationStatus.VALID
    assert result.errors == []
    assert result.metadata['content_type'] == 'image/jpeg'


@pytest.mark.django_db
def test_media_validation_invalid_mime(settings):
    settings.ALLOWED_TYPES = ['image/jpeg']
    upload = _jpeg_upload(content_type='text/plain')

    result = validate_uploaded_media(upload, UserNewsSubmission.MediaType.IMAGE)

    assert result.valid is False
    assert result.status == UserNewsSubmission.ValidationStatus.INVALID
    assert 'Invalid MIME type.' in result.errors


@pytest.mark.django_db
def test_media_validation_oversize_file(settings):
    settings.ALLOWED_TYPES = ['image/jpeg']
    settings.MAX_IMAGE_MB = 0
    upload = _jpeg_upload()

    result = validate_uploaded_media(upload, UserNewsSubmission.MediaType.IMAGE)

    assert result.valid is False
    assert 'File too large.' in result.errors


@pytest.mark.django_db
def test_media_validation_rejects_fake_image_signature(settings):
    settings.ALLOWED_TYPES = ['image/jpeg']
    upload = SimpleUploadedFile('photo.jpg', b'not really a jpeg', content_type='image/jpeg')

    result = validate_uploaded_media(upload, UserNewsSubmission.MediaType.IMAGE)

    assert result.valid is False
    assert 'Invalid file signature.' in result.errors


@pytest.mark.django_db
def test_media_validation_rejects_unsupported_video_signature(settings):
    settings.ALLOWED_TYPES = ['video/mp4']
    upload = SimpleUploadedFile('clip.mp4', b'not really an mp4', content_type='video/mp4')

    result = validate_uploaded_media(upload, UserNewsSubmission.MediaType.VIDEO)

    assert result.valid is False
    assert 'Invalid file signature.' in result.errors


@pytest.mark.django_db
def test_media_validation_resets_file_pointer(settings):
    settings.ALLOWED_TYPES = ['image/jpeg']
    upload = _jpeg_upload()
    upload.seek(3)

    validate_uploaded_media(upload, UserNewsSubmission.MediaType.IMAGE)

    assert upload.tell() == 3


@pytest.mark.django_db
def test_upload_media_success(authenticated_client, verified_submission, settings, tmp_path):
    client, _user = authenticated_client
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    upload = _jpeg_upload()

    response = client.post(
        '/api/v1/ugc/upload-media/',
        {
            'submission_id': str(verified_submission.id),
            'mobile': verified_submission.mobile,
            'media_type': UserNewsSubmission.MediaType.IMAGE,
            'file': upload,
        },
        format='multipart',
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['upload_status'] == UserNewsSubmission.UploadStatus.READY
    assert data['validation_status'] == UserNewsSubmission.ValidationStatus.VALID
    assert data['media_type'] == UserNewsSubmission.MediaType.IMAGE
    verified_submission.refresh_from_db()
    assert verified_submission.media_url
    assert verified_submission.thumbnail_url == verified_submission.media_url
    assert verified_submission.media_metadata['provider'] == 'local'


@pytest.mark.django_db
def test_upload_media_accepts_multiple_files(authenticated_client, verified_submission, settings, tmp_path):
    client, _user = authenticated_client
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    settings.UGC_MAX_MEDIA_ITEMS = 3

    response = client.post(
        '/api/v1/ugc/upload-media/',
        {
            'submission_id': str(verified_submission.id),
            'mobile': verified_submission.mobile,
            'media_type': UserNewsSubmission.MediaType.IMAGE,
            'files': [_jpeg_upload('first.jpg'), _jpeg_upload('second.jpg')],
        },
        format='multipart',
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert len(data['media_items']) == 2
    assert data['media_items'][0]['is_primary'] is True
    assert data['media_items'][1]['is_primary'] is False
    assert data['media_items'][0]['upload_status'] == UserNewsSubmission.UploadStatus.READY
    assert data['media_items'][1]['upload_status'] == UserNewsSubmission.UploadStatus.READY

    verified_submission.refresh_from_db()
    assert verified_submission.media_url == data['media_items'][0]['media_url']
    assert UserNewsSubmissionMedia.objects.filter(submission=verified_submission).count() == 2


@pytest.mark.django_db
def test_upload_media_requires_auth(verified_submission):
    client = APIClient()
    upload = SimpleUploadedFile('photo.jpg', b'abc', content_type='image/jpeg')

    response = client.post(
        '/api/v1/ugc/upload-media/',
        {
            'submission_id': str(verified_submission.id),
            'mobile': verified_submission.mobile,
            'media_type': UserNewsSubmission.MediaType.IMAGE,
            'file': upload,
        },
        format='multipart',
    )

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_upload_media_reuses_bound_verified_mobile_without_new_otp(authenticated_client, verified_submission, settings, tmp_path):
    client, user = authenticated_client
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    RateLimitService.mark_mobile_verified(user, verified_submission.mobile)
    UserOTP.objects.filter(mobile=verified_submission.mobile).delete()

    response = client.post(
        '/api/v1/ugc/upload-media/',
        {
            'submission_id': str(verified_submission.id),
            'mobile': verified_submission.mobile,
            'media_type': UserNewsSubmission.MediaType.IMAGE,
            'file': _jpeg_upload(),
        },
        format='multipart',
    )

    assert response.status_code == 200, response.content
    assert response.json()['data']['upload_status'] == UserNewsSubmission.UploadStatus.READY

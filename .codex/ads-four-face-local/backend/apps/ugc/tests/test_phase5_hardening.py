from datetime import timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import SubmissionReport, UGCAnalytics, UGCUserProfile, UserNewsSubmission, UserOTP
from apps.ugc.selectors import get_ugc_feed_queryset
from apps.ugc.services.analytics_service import UGCAnalyticsService
from apps.ugc.services.media_cleanup_service import MediaCleanupService
from apps.ugc.services.media_processing_service import MediaProcessingService


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        email='ugc-phase5@example.com',
        password='pass12345',
        full_name='UGC Phase5 User',
    )


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='ugc-phase5-admin@example.com',
        password='pass12345',
        full_name='UGC Phase5 Admin',
        is_staff=True,
        is_admin=True,
    )


def _client_for(user):
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def _verify_mobile(mobile='9876543210'):
    UserOTP.objects.create(
        mobile=mobile,
        otp_code='123456',
        verified=True,
        expires_at=timezone.now() + timedelta(minutes=5),
    )


def _jpeg_upload(name='photo.jpg'):
    from PIL import Image

    buffer = BytesIO()
    Image.new('RGB', (1, 1), color='white').save(buffer, format='JPEG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/jpeg')


def _submission(user, status=UserNewsSubmission.Status.PENDING_REVIEW, **overrides):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile=overrides.get('mobile', '9876543210'),
        title=overrides.get('title', 'Phase5 submission'),
        description='Phase5 description',
        content_type=UserNewsSubmission.ContentType.IMAGE,
        media_type=overrides.get('media_type', UserNewsSubmission.MediaType.IMAGE),
        media_url=overrides.get('media_url', ''),
        thumbnail_url=overrides.get('thumbnail_url', ''),
        media_metadata=overrides.get('media_metadata', {'publication_level': 'global'}),
        upload_status=overrides.get('upload_status', UserNewsSubmission.UploadStatus.PENDING),
        location_lat='17.385044',
        location_lon='78.486671',
        district=overrides.get('district', 'Hyderabad'),
        state=overrides.get('state', 'Telangana'),
        country='India',
        status=status,
        mobile_verified=True,
        duplicate_flagged=overrides.get('duplicate_flagged', False),
    )


@pytest.mark.django_db
def test_async_processing_enqueue(monkeypatch, settings, tmp_path, user):
    settings.MEDIA_ROOT = tmp_path
    settings.ALLOWED_TYPES = ['image/jpeg']
    _verify_mobile()
    submission = _submission(user)
    client = _client_for(user)
    calls = []

    def fake_delay(submission_id):
        calls.append(submission_id)

    monkeypatch.setattr('apps.ugc.tasks.process_ugc_media.delay', fake_delay)

    response = client.post(
        '/api/v1/ugc/upload-media/',
        {
            'submission_id': str(submission.id),
            'mobile': submission.mobile,
            'media_type': UserNewsSubmission.MediaType.IMAGE,
            'file': _jpeg_upload(),
        },
        format='multipart',
    )

    assert response.status_code == 200, response.content
    assert calls == [str(submission.id)]
    submission.refresh_from_db()
    assert submission.upload_status == UserNewsSubmission.UploadStatus.PROCESSING


@pytest.mark.django_db
def test_processing_success(settings, tmp_path, user):
    settings.MEDIA_ROOT = tmp_path
    path = default_storage.save('ugc/test/photo.jpg', ContentFile(b'abc'))
    submission = _submission(
        user,
        media_url=default_storage.url(path),
        media_metadata={'storage_path': path},
        upload_status=UserNewsSubmission.UploadStatus.PROCESSING,
    )

    result = MediaProcessingService.process_submission_media(submission.id)

    submission.refresh_from_db()
    assert result['status'] == 'success'
    assert submission.upload_status == UserNewsSubmission.UploadStatus.READY
    assert submission.thumbnail_url == submission.media_url
    assert submission.media_metadata['metadata_extracted'] is True


@pytest.mark.django_db
def test_processing_generates_video_thumbnail(settings, tmp_path, monkeypatch, user):
    settings.MEDIA_ROOT = tmp_path
    settings.VIDEO_THUMBNAIL_CAPTURE_SECONDS = 1.0
    path = default_storage.save('ugc/test/video.mp4', ContentFile(b'fake-video-bytes'))
    submission = _submission(
        user,
        media_type=UserNewsSubmission.MediaType.VIDEO,
        media_url=default_storage.url(path),
        media_metadata={'storage_path': path},
        upload_status=UserNewsSubmission.UploadStatus.PROCESSING,
    )

    def fake_run(command, check, capture_output, text, timeout):
        Path(command[-1]).write_bytes(b'fake-jpeg-bytes')
        return SimpleNamespace(stdout='', stderr='')

    monkeypatch.setattr('apps.ugc.services.media_service.subprocess.run', fake_run)

    result = MediaProcessingService.process_submission_media(submission.id)

    submission.refresh_from_db()
    assert result['status'] == 'success'
    assert submission.upload_status == UserNewsSubmission.UploadStatus.READY
    assert submission.thumbnail_url.endswith('.jpg')
    assert submission.media_metadata['thumbnail_storage_path'].endswith('/thumbnails/video.jpg')
    assert default_storage.exists(submission.media_metadata['thumbnail_storage_path'])


@pytest.mark.django_db
def test_processing_keeps_video_ready_when_thumbnail_generation_unavailable(settings, tmp_path, monkeypatch, user):
    settings.MEDIA_ROOT = tmp_path
    path = default_storage.save('ugc/test/no-ffmpeg.mp4', ContentFile(b'fake-video-bytes'))
    submission = _submission(
        user,
        media_type=UserNewsSubmission.MediaType.VIDEO,
        media_url=default_storage.url(path),
        media_metadata={'storage_path': path},
        upload_status=UserNewsSubmission.UploadStatus.PROCESSING,
    )

    def fake_run(*args, **kwargs):
        raise FileNotFoundError('ffmpeg')

    monkeypatch.setattr('apps.ugc.services.media_service.subprocess.run', fake_run)

    result = MediaProcessingService.process_submission_media(submission.id)

    submission.refresh_from_db()
    assert result['status'] == 'success'
    assert submission.upload_status == UserNewsSubmission.UploadStatus.READY
    assert submission.thumbnail_url == ''
    assert 'thumbnail_storage_path' not in submission.media_metadata


@pytest.mark.django_db
def test_processing_failure(user):
    submission = _submission(
        user,
        media_url='/media/missing.jpg',
        media_metadata={'storage_path': 'missing/file.jpg'},
        upload_status=UserNewsSubmission.UploadStatus.PROCESSING,
    )

    result = MediaProcessingService.process_submission_media(submission.id)

    submission.refresh_from_db()
    assert result['status'] == 'failed'
    assert submission.upload_status == UserNewsSubmission.UploadStatus.FAILED
    assert submission.media_metadata['processing_errors']


@pytest.mark.django_db
def test_moderation_queue_visibility(user, admin_user):
    _submission(user, status=UserNewsSubmission.Status.FLAGGED, duplicate_flagged=True)
    client = _client_for(admin_user)

    response = client.get('/api/v1/ugc/moderation/queue/?status=FLAGGED&duplicate_flagged=true')

    assert response.status_code == 200
    data = response.json()['data']
    assert len(data) == 1
    assert data[0]['status'] == UserNewsSubmission.Status.FLAGGED
    assert data[0]['duplicate_flagged'] is True


@pytest.mark.django_db
def test_moderation_queue_admin_only(user):
    _submission(user, status=UserNewsSubmission.Status.FLAGGED)

    response = _client_for(user).get('/api/v1/ugc/moderation/queue/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_selector_pagination_queryset(user):
    _submission(user, status=UserNewsSubmission.Status.APPROVED, title='Visible')
    _submission(user, status=UserNewsSubmission.Status.REJECTED, title='Hidden')

    queryset = get_ugc_feed_queryset(user=None)

    assert list(queryset.values_list('title', flat=True)) == ['Visible']


@pytest.mark.django_db
def test_analytics_creation(user):
    approved = _submission(user, status=UserNewsSubmission.Status.APPROVED)
    _submission(user, status=UserNewsSubmission.Status.REJECTED)
    UGCUserProfile.objects.create(user=user, reporter_level=UGCUserProfile.ReporterLevel.TRUSTED_REPORTER)
    SubmissionReport.objects.create(submission=approved, reporter_user=user, reason='spam')

    analytics = UGCAnalyticsService.create_snapshot()

    assert UGCAnalytics.objects.count() == 1
    assert analytics.approval_rate == 0.5
    assert analytics.rejection_rate == 0.5
    assert analytics.report_count == 1
    assert analytics.trust_distribution[UGCUserProfile.ReporterLevel.TRUSTED_REPORTER] == 1


@pytest.mark.django_db
def test_cleanup_dry_run(settings, tmp_path, user):
    settings.MEDIA_ROOT = tmp_path
    path = default_storage.save('ugc/rejected/photo.jpg', ContentFile(b'abc'))
    _submission(
        user,
        status=UserNewsSubmission.Status.REJECTED,
        media_url=default_storage.url(path),
        media_metadata={'storage_path': path},
    )

    result = MediaCleanupService.cleanup_rejected_content_media(dry_run=True)

    assert result == {'dry_run': True, 'deleted': 0, 'candidates': 1}
    assert default_storage.exists(path)


@pytest.mark.django_db
def test_cleanup_execution(settings, tmp_path, user):
    settings.MEDIA_ROOT = tmp_path
    path = default_storage.save('ugc/rejected/photo.jpg', ContentFile(b'abc'))
    submission = _submission(
        user,
        status=UserNewsSubmission.Status.REJECTED,
        media_url=default_storage.url(path),
        thumbnail_url=default_storage.url(path),
        media_metadata={'storage_path': path},
    )

    result = MediaCleanupService.cleanup_rejected_content_media(dry_run=False)

    submission.refresh_from_db()
    assert result == {'dry_run': False, 'deleted': 1, 'candidates': 1}
    assert submission.media_url == ''
    assert submission.media_metadata == {}
    assert not default_storage.exists(path)

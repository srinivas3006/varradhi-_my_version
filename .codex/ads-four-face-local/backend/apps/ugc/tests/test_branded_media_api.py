from datetime import timedelta
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import ModerationLog, UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.services.moderation_service import ModerationService
from apps.ugc.validators.workflow_validator import WorkflowTransitionError


def _jpeg_upload(name='branded.jpg'):
    from PIL import Image

    buffer = BytesIO()
    Image.new('RGB', (1, 1), color='white').save(buffer, format='JPEG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/jpeg')


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.fixture
def reporter(db):
    return get_user_model().objects.create_user(
        email='reporter-branded@example.com',
        password='pass12345',
        full_name='Reporter',
    )


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='admin-branded@example.com',
        password='pass12345',
        full_name='Admin',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )


def _submission(user, **overrides):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=overrides.pop('title', 'Submitted media'),
        description='UGC with media',
        content_type=overrides.pop('content_type', UserNewsSubmission.ContentType.IMAGE),
        media_type=overrides.pop('media_type', UserNewsSubmission.MediaType.IMAGE),
        media_url=overrides.pop('media_url', 'https://example.com/original.jpg'),
        location_lat='17.385044',
        location_lon='78.486671',
        district='Suryapet',
        state='Telangana',
        status=overrides.pop('status', UserNewsSubmission.Status.PENDING_REVIEW),
        mobile_verified=True,
        created_at=timezone.now() - timedelta(minutes=1),
        **overrides,
    )


@pytest.mark.django_db
def test_anonymous_cannot_upload_branded_media(reporter):
    submission = _submission(reporter)

    response = APIClient().post(
        f'/api/v1/ugc/admin/submissions/{submission.id}/branded-media/',
        {'file': _jpeg_upload()},
        format='multipart',
    )

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_non_admin_cannot_upload_branded_media(reporter):
    submission = _submission(reporter)

    response = _client_for(reporter).post(
        f'/api/v1/ugc/admin/submissions/{submission.id}/branded-media/',
        {'file': _jpeg_upload()},
        format='multipart',
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_admin_uploads_branded_media_preserving_original(reporter, admin_user, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    submission = _submission(reporter)

    response = _client_for(admin_user).post(
        f'/api/v1/ugc/admin/submissions/{submission.id}/branded-media/',
        {'file': _jpeg_upload(), 'notes': 'VARADHI watermark applied.'},
        format='multipart',
    )

    assert response.status_code == 200, response.content
    submission.refresh_from_db()
    assert submission.original_media_url == 'https://example.com/original.jpg'
    assert submission.branded_media_url
    assert submission.media_url == submission.branded_media_url
    assert submission.branded_by == admin_user
    assert submission.branded_at is not None
    assert submission.admin_notes == 'VARADHI watermark applied.'
    data = response.json()['data']
    assert data['original_media_url'] == 'https://example.com/original.jpg'
    assert data['branded_media_url'] == submission.branded_media_url


@pytest.mark.django_db
def test_admin_replaces_media_and_keeps_workflow_status(reporter, admin_user, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    submission = _submission(reporter, status=UserNewsSubmission.Status.APPROVED)
    old_item = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://example.com/duplicate.jpg',
        thumbnail_url='https://example.com/duplicate.jpg',
        is_primary=True,
    )

    response = _client_for(admin_user).post(
        f'/admin/api/ugc/submissions/{submission.id}/media/replace/',
        {'file': _jpeg_upload('corrected.jpg'), 'notes': 'Removed duplicate upload.'},
        format='multipart',
    )

    assert response.status_code == 200, response.content
    submission.refresh_from_db()
    items = list(submission.media_items.all())
    assert submission.status == UserNewsSubmission.Status.APPROVED
    assert submission.content_type == UserNewsSubmission.ContentType.IMAGE
    assert submission.media_type == UserNewsSubmission.MediaType.IMAGE
    assert submission.original_media_url == 'https://example.com/original.jpg'
    assert len(items) == 1
    assert items[0].id != old_item.id
    assert items[0].is_primary is True
    assert items[0].media_url == submission.media_url
    assert items[0].thumbnail_url == submission.thumbnail_url
    assert ModerationLog.objects.filter(
        submission=submission,
        admin_user=admin_user,
        action=ModerationLog.Action.REPLACE_MEDIA,
        old_status=UserNewsSubmission.Status.APPROVED,
        new_status=UserNewsSubmission.Status.APPROVED,
    ).exists()
    data = response.json()['data']
    assert data['status'] == UserNewsSubmission.Status.APPROVED
    assert len(data['media_items']) == 1


@pytest.mark.django_db
def test_admin_media_replace_rejects_invalid_file_without_changing_submission(
    reporter, admin_user, settings, tmp_path
):
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    submission = _submission(reporter)
    original_item = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url=submission.media_url,
        thumbnail_url=submission.media_url,
        is_primary=True,
    )
    invalid_file = SimpleUploadedFile('invalid.txt', b'not media', content_type='text/plain')

    response = _client_for(admin_user).post(
        f'/admin/api/ugc/submissions/{submission.id}/media/replace/',
        {'file': invalid_file},
        format='multipart',
    )

    assert response.status_code == 400
    assert response.json()['errors']['details']['detail'] == 'Unsupported media type.'
    submission.refresh_from_db()
    assert submission.media_url == 'https://example.com/original.jpg'
    assert list(submission.media_items.values_list('id', flat=True)) == [original_item.id]


@pytest.mark.django_db
def test_admin_media_replace_rejects_notes_over_limit(reporter, admin_user, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    submission = _submission(reporter)

    response = _client_for(admin_user).post(
        f'/admin/api/ugc/submissions/{submission.id}/media/replace/',
        {'file': _jpeg_upload(), 'notes': 'x' * 2001},
        format='multipart',
    )

    assert response.status_code == 400
    submission.refresh_from_db()
    assert submission.media_url == 'https://example.com/original.jpg'
    assert not ModerationLog.objects.filter(
        submission=submission,
        action=ModerationLog.Action.REPLACE_MEDIA,
    ).exists()


@pytest.mark.django_db
def test_admin_uploads_branded_media_from_canonical_admin_namespace(reporter, admin_user, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    submission = _submission(reporter)

    response = _client_for(admin_user).post(
        f'/admin/api/ugc/submissions/{submission.id}/branded-media/',
        {'file': _jpeg_upload(), 'notes': 'Canonical admin route.'},
        format='multipart',
    )

    assert response.status_code == 200, response.content
    submission.refresh_from_db()
    assert submission.original_media_url == 'https://example.com/original.jpg'
    assert submission.branded_media_url
    assert submission.admin_notes == 'Canonical admin route.'


@pytest.mark.django_db
def test_admin_upload_branded_media_handles_old_submission_with_only_media_url(reporter, admin_user, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.MEDIA_PROVIDER = 'local'
    settings.ALLOWED_TYPES = ['image/jpeg']
    submission = _submission(reporter, original_media_url='', media_url='https://example.com/legacy.jpg')

    response = _client_for(admin_user).post(
        f'/api/v1/ugc/admin/submissions/{submission.id}/branded-media/',
        {'file': _jpeg_upload()},
        format='multipart',
    )

    assert response.status_code == 200, response.content
    submission.refresh_from_db()
    assert submission.original_media_url == 'https://example.com/legacy.jpg'
    assert submission.media_url == submission.branded_media_url


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=False)
def test_approval_allows_media_without_branding_when_setting_false(reporter, admin_user):
    submission = _submission(reporter)

    updated = ModerationService.approve(submission, admin_user=admin_user)

    assert updated.status == UserNewsSubmission.Status.APPROVED


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=True)
def test_approval_blocks_media_without_branding_when_setting_true(reporter, admin_user):
    submission = _submission(reporter)

    with pytest.raises(WorkflowTransitionError, match='Branded media is required'):
        ModerationService.approve(submission, admin_user=admin_user)


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=True)
def test_approval_allows_text_only_without_branding_when_setting_true(reporter, admin_user):
    submission = _submission(
        reporter,
        content_type=UserNewsSubmission.ContentType.TEXT,
        media_type='',
        media_url='',
    )

    updated = ModerationService.approve(submission, admin_user=admin_user)

    assert updated.status == UserNewsSubmission.Status.APPROVED

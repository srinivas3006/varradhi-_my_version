import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import (
    ModerationLog,
    SubmissionReport,
    UGCUserProfile,
    UserNewsSubmission,
    UserNewsSubmissionMedia,
)
from apps.ugc.selectors import get_ugc_feed_queryset


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='ugc-admin-api@example.com',
        password='pass12345',
        full_name='UGC Admin',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )


@pytest.fixture
def reporter(db):
    return get_user_model().objects.create_user(
        email='ugc-reporter-api@example.com',
        password='pass12345',
        full_name='UGC Reporter',
    )


def _submission(user, status=UserNewsSubmission.Status.PENDING_REVIEW):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title='Admin review story',
        description='Local update',
        location_lat='17.385044',
        location_lon='78.486671',
        district='Suryapet',
        state='Telangana',
        status=status,
        mobile_verified=True,
    )


@pytest.mark.django_db
def test_admin_ugc_reports_and_logs_are_listed(admin_user, reporter):
    submission = _submission(reporter)
    SubmissionReport.objects.create(submission=submission, reporter_user=reporter, reason='spam')
    ModerationLog.objects.create(
        submission=submission,
        admin_user=admin_user,
        action=ModerationLog.Action.FLAG,
        old_status=submission.status,
        new_status=submission.status,
        notes='Needs review',
    )
    client = _client_for(admin_user)

    reports = client.get('/admin/api/ugc/reports/')
    logs = client.get('/admin/api/ugc/moderation-logs/')

    assert reports.status_code == 200, reports.content
    assert logs.status_code == 200, logs.content
    assert reports.json()['data'][0]['reason'] == 'spam'
    assert logs.json()['data'][0]['action'] == ModerationLog.Action.FLAG


@pytest.mark.django_db
def test_admin_dashboard_returns_moderation_summary(admin_user, reporter):
    _submission(reporter, status=UserNewsSubmission.Status.PENDING_REVIEW)
    flagged = _submission(reporter, status=UserNewsSubmission.Status.FLAGGED)
    flagged.duplicate_flagged = True
    flagged.save(update_fields=['duplicate_flagged'])
    client = _client_for(admin_user)

    response = client.get('/admin/api/ugc/dashboard/')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['pending_total'] >= 2
    assert data['duplicate_flagged_count'] == 1
    assert 'recent_queue' in data


@pytest.mark.django_db
def test_admin_can_review_and_dismiss_ugc_reports(admin_user, reporter):
    submission = _submission(reporter)
    review_report = SubmissionReport.objects.create(submission=submission, reporter_user=reporter, reason='spam')
    other = get_user_model().objects.create_user(email='other-reporter@example.com', password='pass12345')
    dismiss_report = SubmissionReport.objects.create(submission=submission, reporter_user=other, reason='fake')
    client = _client_for(admin_user)

    reviewed = client.post(
        f'/admin/api/ugc/reports/{review_report.id}/review/',
        {'notes': 'Confirmed by editor.'},
        format='json',
    )
    dismissed = client.post(
        f'/admin/api/ugc/reports/{dismiss_report.id}/dismiss/',
        {'notes': 'No issue found.'},
        format='json',
    )

    assert reviewed.status_code == 200, reviewed.content
    assert dismissed.status_code == 200, dismissed.content
    review_report.refresh_from_db()
    dismiss_report.refresh_from_db()
    assert review_report.status == SubmissionReport.Status.REVIEWED
    assert review_report.notes == 'Confirmed by editor.'
    assert dismiss_report.status == SubmissionReport.Status.DISMISSED


@pytest.mark.django_db
def test_admin_ugc_profile_actions_and_bulk_action(admin_user, reporter):
    submission = _submission(reporter)
    client = _client_for(admin_user)

    block = client.post(f'/admin/api/ugc/submissions/{submission.id}/block-uploader/', {'notes': 'spam'}, format='json')
    assert block.status_code == 200, block.content
    assert block.json()['data']['is_blocked_uploader'] is True

    bulk = client.post(
        '/admin/api/ugc/submissions/bulk-action/',
        {'ids': [str(submission.id)], 'action': 'increase_trust', 'notes': 'verified'},
        format='json',
    )
    assert bulk.status_code == 200, bulk.content
    assert bulk.json()['data']['updated'] == 1
    assert UGCUserProfile.objects.get(user=reporter).trust_score > 0

    profile = client.get(f'/admin/api/ugc/reporters/{reporter.id}/')
    assert profile.status_code == 200, profile.content
    assert profile.json()['data']['user_email'] == reporter.email


@pytest.mark.django_db
def test_admin_can_patch_ugc_submission_metadata_and_publication_level(admin_user, reporter):
    submission = _submission(reporter)
    client = _client_for(admin_user)

    response = client.patch(
        f'/admin/api/ugc/submissions/{submission.id}/',
        {
            'title': 'Editor corrected title',
            'description': 'Editor corrected description',
            'category': 'local',
            'state': 'Telangana',
            'district': 'Suryapet',
            'subdistrict': 'Mothey',
            'village': 'Kesaram',
            'publication_level': 'district',
            'admin_notes': 'Corrected location and reach.',
        },
        format='json',
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['title'] == 'Editor corrected title'
    assert data['village'] == 'Kesaram'
    assert data['publication_level'] == 'district'
    submission.refresh_from_db()
    assert submission.media_metadata['publication_level'] == 'district'
    edit_log = ModerationLog.objects.get(submission=submission, action=ModerationLog.Action.EDIT)
    assert 'title' in edit_log.notes


@pytest.mark.django_db
def test_admin_detail_and_queue_include_canonical_and_reporter_ids(admin_user, reporter):
    submission = _submission(reporter)
    client = _client_for(admin_user)

    detail = client.get(f'/admin/api/ugc/submissions/{submission.id}/')
    queue = client.get('/admin/api/ugc/queue/')

    assert detail.status_code == 200, detail.content
    assert detail.json()['data']['canonical_state'] is None
    assert detail.json()['data']['canonical_district'] is None
    assert detail.json()['data']['canonical_subdistrict'] is None
    assert detail.json()['data']['canonical_village'] is None
    assert queue.status_code == 200, queue.content
    assert queue.json()['data'][0]['user'] == str(reporter.id)


@pytest.mark.django_db
def test_admin_can_unpublish_edit_and_republish_approved_ugc(admin_user, reporter):
    submission = _submission(reporter, status=UserNewsSubmission.Status.APPROVED)
    submission.media_metadata = {'publication_level': 'global'}
    submission.save(update_fields=['media_metadata', 'updated_at'])
    client = _client_for(admin_user)

    unpublished = client.post(
        f'/admin/api/ugc/submissions/{submission.id}/unpublish/',
        {'notes': 'Published by mistake.'},
        format='json',
    )
    assert unpublished.status_code == 200, unpublished.content
    assert unpublished.json()['data']['status'] == UserNewsSubmission.Status.UNPUBLISHED
    assert not get_ugc_feed_queryset().filter(id=submission.id).exists()

    edited = client.patch(
        f'/admin/api/ugc/submissions/{submission.id}/',
        {'title': 'Corrected before republishing'},
        format='json',
    )
    assert edited.status_code == 200, edited.content

    republished = client.post(
        f'/admin/api/ugc/submissions/{submission.id}/republish/',
        {'notes': 'Corrections completed.'},
        format='json',
    )
    assert republished.status_code == 200, republished.content
    assert republished.json()['data']['status'] == UserNewsSubmission.Status.APPROVED
    assert republished.json()['data']['title'] == 'Corrected before republishing'
    assert get_ugc_feed_queryset().filter(id=submission.id).exists()
    assert list(
        ModerationLog.objects.filter(submission=submission).values_list('action', flat=True)
    )[:3] == [
        ModerationLog.Action.REPUBLISH,
        ModerationLog.Action.EDIT,
        ModerationLog.Action.UNPUBLISH,
    ]


@pytest.mark.django_db
def test_admin_can_reopen_reviewable_ugc(admin_user, reporter):
    rejected = _submission(reporter, status=UserNewsSubmission.Status.REJECTED)
    approved = _submission(reporter, status=UserNewsSubmission.Status.APPROVED)
    client = _client_for(admin_user)

    reopened = client.post(
        f'/admin/api/ugc/submissions/{rejected.id}/reopen/',
        {'notes': 'Review again.'},
        format='json',
    )
    invalid = client.post(
        f'/admin/api/ugc/submissions/{approved.id}/reopen/',
        {'notes': 'Invalid state.'},
        format='json',
    )

    assert reopened.status_code == 200, reopened.content
    assert reopened.json()['data']['status'] == UserNewsSubmission.Status.UNDER_REVIEW
    assert invalid.status_code == 400, invalid.content


@pytest.mark.django_db
def test_admin_must_unpublish_approved_ugc_before_permanent_delete(admin_user, reporter):
    submission = _submission(reporter, status=UserNewsSubmission.Status.APPROVED)
    client = _client_for(admin_user)

    blocked = client.delete(f'/admin/api/ugc/submissions/{submission.id}/')
    assert blocked.status_code == 400, blocked.content
    assert UserNewsSubmission.objects.filter(id=submission.id).exists()

    unpublished = client.post(f'/admin/api/ugc/submissions/{submission.id}/unpublish/', {}, format='json')
    deleted = client.delete(f'/admin/api/ugc/submissions/{submission.id}/')

    assert unpublished.status_code == 200, unpublished.content
    assert deleted.status_code == 204, deleted.content
    assert not UserNewsSubmission.objects.filter(id=submission.id).exists()


@pytest.mark.django_db
def test_admin_title_edit_recalculates_duplicate_status(admin_user, reporter):
    submission = _submission(reporter)
    duplicate = _submission(reporter)
    duplicate.title = 'భారీ వర్షాలతో పంటలకు తీవ్ర నష్టం వాటిల్లింది'
    duplicate.save(update_fields=['title'])
    client = _client_for(admin_user)

    response = client.patch(
        f'/admin/api/ugc/submissions/{submission.id}/',
        {'title': f'  {duplicate.title}...  '},
        format='json',
    )

    assert response.status_code == 200, response.content
    submission.refresh_from_db()
    assert submission.duplicate_flagged is True
    assert submission.duplicate_matches[0]['id'] == str(duplicate.id)
    assert submission.duplicate_matches[0]['reason'] == 'exact_title'


@pytest.mark.django_db
def test_admin_approve_can_set_ugc_publication_level(admin_user, reporter):
    submission = _submission(reporter)
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/ugc/submissions/{submission.id}/approve/',
        {'notes': 'Verified for state reach.', 'publication_level': 'state'},
        format='json',
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['status'] == UserNewsSubmission.Status.APPROVED
    assert data['publication_level'] == 'state'
    submission.refresh_from_db()
    assert submission.media_metadata['publication_level'] == 'state'


@pytest.mark.django_db
def test_admin_approve_accepts_raw_pending_submission(admin_user, reporter):
    submission = _submission(reporter, status=UserNewsSubmission.Status.PENDING)
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/ugc/submissions/{submission.id}/approve/',
        {'notes': 'Verified directly from queue.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert response.json()['data']['status'] == UserNewsSubmission.Status.APPROVED
    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.APPROVED


@pytest.mark.django_db
def test_admin_approve_rejects_invalid_publication_level_before_transition(admin_user, reporter):
    submission = _submission(reporter)
    client = _client_for(admin_user)

    response = client.post(
        f'/admin/api/ugc/submissions/{submission.id}/approve/',
        {'publication_level': 'planet'},
        format='json',
    )

    assert response.status_code == 400, response.content
    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.PENDING_REVIEW


@pytest.mark.django_db(transaction=True)
def test_admin_can_remove_secondary_ugc_media(admin_user, reporter, monkeypatch):
    submission = _submission(reporter)
    primary = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.example.com/primary.jpg',
        thumbnail_url='https://cdn.example.com/primary.jpg',
        is_primary=True,
        sort_order=0,
    )
    duplicate = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.example.com/duplicate.jpg',
        thumbnail_url='https://cdn.example.com/duplicate.jpg',
        media_metadata={'provider': 's3', 'storage_path': 'ugc/duplicate.jpg'},
        sort_order=1,
    )
    submission.media_url = primary.media_url
    submission.thumbnail_url = primary.thumbnail_url
    submission.media_type = primary.media_type
    submission.content_type = UserNewsSubmission.ContentType.IMAGE
    submission.save(update_fields=['media_url', 'thumbnail_url', 'media_type', 'content_type'])
    deleted_paths = []
    monkeypatch.setattr(
        'apps.ugc.services.admin_media_service.MediaService.delete_media',
        lambda _service, path: deleted_paths.append(path),
    )

    response = _client_for(admin_user).delete(
        f'/admin/api/ugc/submissions/{submission.id}/media/{duplicate.id}/',
        {'notes': 'Duplicate image removed.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert [item['id'] for item in data['media_items']] == [str(primary.id)]
    assert data['media_url'] == primary.media_url
    assert deleted_paths == ['ugc/duplicate.jpg']
    log = ModerationLog.objects.get(submission=submission, action=ModerationLog.Action.REMOVE_MEDIA)
    assert log.admin_user == admin_user
    assert log.notes == 'Duplicate image removed.'


@pytest.mark.django_db
def test_admin_removing_primary_promotes_next_media_and_syncs_submission(admin_user, reporter):
    submission = _submission(reporter, status=UserNewsSubmission.Status.APPROVED)
    old_primary = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.example.com/old.jpg',
        thumbnail_url='https://cdn.example.com/old.jpg',
        is_primary=True,
        sort_order=0,
    )
    replacement = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.VIDEO,
        media_url='https://cdn.example.com/replacement.mp4',
        thumbnail_url='https://cdn.example.com/replacement.jpg',
        original_media_url='https://cdn.example.com/replacement-original.mp4',
        media_metadata={'provider': 's3', 'storage_path': 'ugc/replacement.mp4'},
        upload_status=UserNewsSubmission.UploadStatus.READY,
        validation_status=UserNewsSubmission.ValidationStatus.VALID,
        sort_order=1,
    )
    submission.media_url = old_primary.media_url
    submission.thumbnail_url = old_primary.thumbnail_url
    submission.media_type = old_primary.media_type
    submission.content_type = UserNewsSubmission.ContentType.IMAGE
    submission.save(update_fields=['media_url', 'thumbnail_url', 'media_type', 'content_type'])

    response = _client_for(admin_user).delete(
        f'/admin/api/ugc/submissions/{submission.id}/media/{old_primary.id}/'
    )

    assert response.status_code == 200, response.content
    submission.refresh_from_db()
    replacement.refresh_from_db()
    assert replacement.is_primary is True
    assert submission.status == UserNewsSubmission.Status.APPROVED
    assert submission.content_type == UserNewsSubmission.ContentType.VIDEO
    assert submission.media_url == replacement.media_url
    assert submission.thumbnail_url == replacement.thumbnail_url
    assert submission.original_media_url == replacement.original_media_url


@pytest.mark.django_db
def test_admin_cannot_remove_last_ugc_media_item(admin_user, reporter):
    submission = _submission(reporter)
    media = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.example.com/only.jpg',
        is_primary=True,
    )

    response = _client_for(admin_user).delete(
        f'/admin/api/ugc/submissions/{submission.id}/media/{media.id}/'
    )

    assert response.status_code == 400, response.content
    assert UserNewsSubmissionMedia.objects.filter(pk=media.pk).exists()
    assert not ModerationLog.objects.filter(submission=submission, action=ModerationLog.Action.REMOVE_MEDIA).exists()


@pytest.mark.django_db
def test_non_admin_cannot_remove_ugc_media(reporter):
    submission = _submission(reporter)
    media = UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.example.com/one.jpg',
        is_primary=True,
    )
    UserNewsSubmissionMedia.objects.create(
        submission=submission,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://cdn.example.com/two.jpg',
        sort_order=1,
    )

    response = _client_for(reporter).delete(
        f'/admin/api/ugc/submissions/{submission.id}/media/{media.id}/'
    )

    assert response.status_code == 403, response.content
    assert UserNewsSubmissionMedia.objects.filter(pk=media.pk).exists()


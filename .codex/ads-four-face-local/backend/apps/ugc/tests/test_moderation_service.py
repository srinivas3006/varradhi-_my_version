import pytest
from django.contrib.auth import get_user_model

from apps.ugc.models import ModerationLog, UserNewsSubmission
from apps.ugc.services.moderation_service import ModerationService


@pytest.fixture
def submission(db):
    user = get_user_model().objects.create_user(
        email='ugc-moderation@example.com',
        password='pass12345',
        full_name='UGC Moderator Target',
    )
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title='Broken street light',
        description='Street light is broken.',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        mobile_verified=True,
    )


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='ugc-admin@example.com',
        password='pass12345',
        full_name='UGC Admin',
        is_staff=True,
        is_admin=True,
    )


@pytest.mark.django_db
def test_moderation_approve(submission, admin_user):
    ModerationService.submit_for_review(submission, admin_user=admin_user)
    ModerationService.approve(submission, admin_user=admin_user, notes='Looks good.')

    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.APPROVED
    assert submission.admin_notes == 'Looks good.'
    assert submission.published_at is not None


@pytest.mark.django_db
def test_republish_refreshes_publication_time(submission, admin_user):
    ModerationService.approve(submission, admin_user=admin_user)
    first_published_at = submission.published_at
    ModerationService.unpublish(submission, admin_user=admin_user)

    assert submission.published_at == first_published_at

    ModerationService.republish(submission, admin_user=admin_user)

    assert submission.status == UserNewsSubmission.Status.APPROVED
    assert submission.published_at > first_published_at


@pytest.mark.django_db
def test_moderation_reject(submission, admin_user):
    ModerationService.submit_for_review(submission, admin_user=admin_user)
    ModerationService.reject(submission, admin_user=admin_user, notes='Insufficient detail.')

    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.REJECTED


@pytest.mark.django_db
def test_moderation_audit_log(submission, admin_user):
    ModerationService.submit_for_review(submission, admin_user=admin_user)
    ModerationService.flag(submission, admin_user=admin_user, notes='Needs verification.')

    log = ModerationLog.objects.filter(submission=submission, action=ModerationLog.Action.FLAG).get()
    assert log.admin_user == admin_user
    assert log.action == ModerationLog.Action.FLAG
    assert log.old_status == UserNewsSubmission.Status.PENDING_REVIEW
    assert log.new_status == UserNewsSubmission.Status.FLAGGED
    assert log.notes == 'Needs verification.'


@pytest.mark.django_db
def test_moderation_approve_auto_submits_pending_submission(submission, admin_user):
    ModerationService.approve(submission, admin_user=admin_user, notes='Verified directly.')

    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.APPROVED
    transitions = list(
        ModerationLog.objects.filter(submission=submission)
        .order_by('created_at')
        .values_list('old_status', 'new_status')
    )
    assert transitions == [
        (UserNewsSubmission.Status.PENDING, UserNewsSubmission.Status.PENDING_REVIEW),
        (UserNewsSubmission.Status.PENDING_REVIEW, UserNewsSubmission.Status.APPROVED),
    ]


@pytest.mark.django_db
def test_moderation_reject_auto_submits_pending_submission(submission, admin_user):
    ModerationService.reject(submission, admin_user=admin_user, notes='Not enough detail.')

    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.REJECTED


@pytest.mark.django_db
def test_moderation_flag_auto_submits_pending_submission(submission, admin_user):
    ModerationService.flag(submission, admin_user=admin_user, notes='Needs verification.')

    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.FLAGGED

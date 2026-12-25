import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory

from apps.ugc.admin import UserNewsSubmissionAdmin
from apps.ugc.models import UGCBookmark, UGCReaction, UserNewsSubmission


def _user(email):
    return get_user_model().objects.create_user(email=email, password='pass12345')


def _submission(user):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title='Admin delete story',
        description='Delete from Django admin',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        district='Hyderabad',
        state='Telangana',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
    )


def _request(admin_user):
    request = RequestFactory().post('/admin/ugc/usernewssubmission/')
    request.user = admin_user
    return request


@pytest.mark.django_db
def test_django_admin_bulk_delete_removes_ugc_engagement_rows_first():
    admin_user = _user('ugc-admin-delete@example.com')
    reporter = _user('ugc-reporter-delete@example.com')
    reader = _user('ugc-reader-delete@example.com')
    submission = _submission(reporter)
    UGCReaction.objects.create(submission=submission, user=reader, reaction_type=UGCReaction.ReactionType.LIKE)
    UGCBookmark.objects.create(submission=submission, user=reader)
    model_admin = UserNewsSubmissionAdmin(UserNewsSubmission, admin.site)

    model_admin.delete_queryset(_request(admin_user), UserNewsSubmission.objects.filter(pk=submission.pk))

    assert not UGCReaction.objects.filter(submission_id=submission.pk).exists()
    assert not UGCBookmark.objects.filter(submission_id=submission.pk).exists()
    assert not UserNewsSubmission.objects.filter(pk=submission.pk).exists()


@pytest.mark.django_db
def test_django_admin_single_delete_removes_ugc_engagement_rows_first():
    admin_user = _user('ugc-admin-single-delete@example.com')
    reporter = _user('ugc-reporter-single-delete@example.com')
    submission = _submission(reporter)
    UGCReaction.objects.create(submission=submission, guest_actor_hash='guest-delete', reaction_type=UGCReaction.ReactionType.DISLIKE)
    model_admin = UserNewsSubmissionAdmin(UserNewsSubmission, admin.site)

    model_admin.delete_model(_request(admin_user), submission)

    assert not UGCReaction.objects.filter(submission_id=submission.pk).exists()
    assert not UserNewsSubmission.objects.filter(pk=submission.pk).exists()

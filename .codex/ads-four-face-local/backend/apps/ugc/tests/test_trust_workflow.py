from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import ModerationLog, SubmissionReport, UGCUserProfile, UserNewsSubmission, UserOTP
from apps.articles.services.reaction_service import ArticleReactionService
from apps.ugc.services.duplicate_service import DuplicateService
from apps.ugc.services.moderation_service import ModerationService
from apps.ugc.services.rate_limit_service import RateLimitService


def _payload(title='Road damage near market', mobile='9876543210'):
    return {
        'mobile': mobile,
        'title': title,
        'description': 'A large pothole is blocking traffic near the main market.',
        'category': 'civic',
        'content_type': 'TEXT',
        'location_lat': '17.385044',
        'location_lon': '78.486671',
        'district': 'Hyderabad',
        'state': 'Telangana',
        'country': 'India',
    }


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        email='ugc-phase3@example.com',
        password='pass12345',
        full_name='UGC Phase3 User',
    )


@pytest.fixture
def api_client(user):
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


def _submission(user, title='Road damage near market'):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description='A large pothole is blocking traffic near the main market.',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        district='Hyderabad',
        state='Telangana',
        country='India',
        mobile_verified=True,
    )


@pytest.mark.django_db
def test_daily_upload_limit(api_client, user, settings):
    settings.UGC_VERIFIED_DAILY_UPLOAD_LIMIT = 1
    _verify_mobile()

    first = api_client.post('/api/v1/ugc/submit/', _payload('First issue'), format='json')
    second = api_client.post('/api/v1/ugc/submit/', _payload('Second issue'), format='json')

    assert first.status_code == 201, first.content
    assert second.status_code == 400
    assert second.json()['errors']['message'] == 'Daily upload limit reached.'
    assert RateLimitService.get_profile(user).daily_upload_count == 1


@pytest.mark.django_db
def test_blocked_uploader_rejected(api_client, user):
    _verify_mobile()
    profile = RateLimitService.mark_mobile_verified(user)
    profile.is_blocked_uploader = True
    profile.save(update_fields=['is_blocked_uploader', 'updated_at'])

    response = api_client.post('/api/v1/ugc/submit/', _payload(), format='json')

    assert response.status_code == 400
    assert response.json()['errors']['message'] == 'Uploader is blocked.'


@pytest.mark.django_db
def test_duplicate_detection(user):
    _submission(user, title='Road damage near market')

    result = DuplicateService.detect(_payload(title='Road damage near market'))

    assert result.review_required is True
    assert result.duplicate_score >= 0.75
    assert result.duplicate_matches


@pytest.mark.django_db
def test_exact_telugu_title_is_duplicate_without_matching_location(user):
    title = 'భారీ వర్షాలతో పంటలకు తీవ్ర నష్టం వాటిల్లింది'
    existing = _submission(user, title=title)
    existing.location_lat = '19.100000'
    existing.location_lon = '80.100000'
    existing.district = ''
    existing.state = ''
    existing.save(update_fields=['location_lat', 'location_lon', 'district', 'state'])

    payload = _payload(title=f'  {title}...  ')
    payload['district'] = 'Anakapalli'
    payload['state'] = 'Andhra Pradesh'
    result = DuplicateService.detect(payload)

    assert result.review_required is True
    assert result.duplicate_score >= Decimal('0.950')
    assert result.duplicate_matches[0]['reason'] == 'exact_title'


@pytest.mark.django_db
def test_reordered_title_and_matching_description_are_duplicate(user):
    _submission(user, title='Market road damage blocks traffic today')
    payload = _payload(title='Today traffic blocked by damage on market road')

    result = DuplicateService.detect(payload)

    assert result.review_required is True
    assert result.duplicate_matches[0]['signals']['description'] == 1.0


@pytest.mark.django_db
def test_unrelated_story_is_not_duplicate(user):
    _submission(user, title='Road damage near market')
    payload = _payload(title='Local school celebrates annual sports day')
    payload['description'] = 'Students received medals after several athletics competitions.'
    payload['category'] = 'education'
    payload['location_lat'] = '19.100000'
    payload['location_lon'] = '80.100000'
    payload['district'] = 'Anakapalli'
    payload['state'] = 'Andhra Pradesh'

    result = DuplicateService.detect(payload)

    assert result.review_required is False


@pytest.mark.django_db
def test_duplicate_recalculation_command_is_dry_run_by_default(user):
    first = _submission(user, title='Repeated local report with enough title text')
    second = _submission(user, title='Repeated local report with enough title text')

    dry_run_output = StringIO()
    call_command('recalculate_ugc_duplicates', stdout=dry_run_output)
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.duplicate_flagged is False
    assert second.duplicate_flagged is False
    assert 'DRY RUN' in dry_run_output.getvalue()

    call_command('recalculate_ugc_duplicates', '--apply', stdout=StringIO())
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.duplicate_flagged is True
    assert second.duplicate_flagged is True


@pytest.mark.django_db
def test_report_create(api_client, user):
    submission = _submission(user)

    response = api_client.post(
        '/api/v1/ugc/report/',
        {'submission_id': str(submission.id), 'reason': 'spam', 'notes': 'Looks suspicious.'},
        format='json',
    )

    assert response.status_code == 201, response.content
    assert SubmissionReport.objects.filter(submission=submission, reporter_user=user).exists()


@pytest.mark.django_db
def test_duplicate_report_prevention(api_client, user):
    submission = _submission(user)
    payload = {'submission_id': str(submission.id), 'reason': 'spam'}

    first = api_client.post('/api/v1/ugc/report/', payload, format='json')
    second = api_client.post('/api/v1/ugc/report/', payload, format='json')

    assert first.status_code == 201
    assert second.status_code == 400
    assert second.json()['errors']['message'] == 'Submission already reported by this user.'
    assert SubmissionReport.objects.filter(submission=submission, reporter_user=user).count() == 1


@pytest.mark.django_db
def test_guest_can_report_submission_with_device_id(user):
    submission = _submission(user)

    response = APIClient().post(
        '/api/v1/ugc/report/',
        {'submission_id': str(submission.id), 'reason': 'mistake', 'notes': 'Mistakes observed - wrong village.'},
        format='json',
        HTTP_X_DEVICE_ID='ugc-guest-device',
    )

    assert response.status_code == 201, response.content
    guest_hash = ArticleReactionService.hash_guest_actor('ugc-guest-device')
    assert SubmissionReport.objects.filter(
        submission=submission,
        reporter_user__isnull=True,
        guest_actor_hash=guest_hash,
    ).exists()


@pytest.mark.django_db
def test_duplicate_guest_submission_report_prevention(user):
    submission = _submission(user)
    client = APIClient()
    payload = {'submission_id': str(submission.id), 'reason': 'spam'}

    first = client.post('/api/v1/ugc/report/', payload, format='json', HTTP_X_DEVICE_ID='ugc-guest-device')
    second = client.post('/api/v1/ugc/report/', payload, format='json', HTTP_X_DEVICE_ID='ugc-guest-device')

    assert first.status_code == 201
    assert second.status_code == 400
    assert second.json()['errors']['message'] == 'Submission already reported by this device.'


@pytest.mark.django_db
def test_guest_submission_report_requires_device_id(user):
    submission = _submission(user)

    response = APIClient().post(
        '/api/v1/ugc/report/',
        {'submission_id': str(submission.id), 'reason': 'spam'},
        format='json',
    )

    assert response.status_code == 400
    assert response.json()['errors']['details']['device_id'] == 'X-Device-ID is required for guest reports.'


@pytest.mark.django_db
def test_workflow_escalation(api_client, user):
    _verify_mobile()
    _submission(user, title='Road damage near market')

    response = api_client.post('/api/v1/ugc/submit/', _payload(title='Road damage near market'), format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['status'] == UserNewsSubmission.Status.FLAGGED
    assert data['duplicate_flagged'] is True
    actions = list(ModerationLog.objects.filter(submission_id=data['id']).values_list('action', flat=True))
    assert actions == [ModerationLog.Action.FLAG, ModerationLog.Action.SUBMIT_FOR_REVIEW]


@pytest.mark.django_db
def test_trust_changes(user):
    submission = _submission(user)
    RateLimitService.mark_mobile_verified(user)

    profile = ModerationService.increase_trust(submission, notes='Reliable report.')
    assert profile.trust_score == 10
    assert ModerationLog.objects.filter(action=ModerationLog.Action.INCREASE_TRUST).exists()

    profile = ModerationService.decrease_trust(submission, notes='Correction.')
    assert profile.trust_score == 0
    assert profile.reporter_level == UGCUserProfile.ReporterLevel.VERIFIED_USER


@pytest.mark.django_db
def test_admin_block_unblock(user):
    submission = _submission(user)

    profile = ModerationService.block_uploader(submission, notes='Unsafe uploads.')
    assert profile.is_blocked_uploader is True
    assert ModerationLog.objects.filter(action=ModerationLog.Action.BLOCK_UPLOADER).exists()

    profile = ModerationService.unblock_uploader(submission, notes='Appeal accepted.')
    assert profile.is_blocked_uploader is False
    assert ModerationLog.objects.filter(action=ModerationLog.Action.UNBLOCK_UPLOADER).exists()


@pytest.mark.django_db
def test_pending_submission_is_auto_submitted_before_approval(user):
    submission = _submission(user)

    ModerationService.approve(submission)

    submission.refresh_from_db()
    assert submission.status == UserNewsSubmission.Status.APPROVED
    assert list(
        ModerationLog.objects.filter(submission=submission)
        .order_by('created_at')
        .values_list('old_status', 'new_status')
    ) == [
        (UserNewsSubmission.Status.PENDING, UserNewsSubmission.Status.PENDING_REVIEW),
        (UserNewsSubmission.Status.PENDING_REVIEW, UserNewsSubmission.Status.APPROVED),
    ]

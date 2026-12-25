import pytest
import re
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import AccountDeletionRequest, DeviceSession
from apps.notifications.models import GuestDeviceSession
from apps.rewards.models import RewardTransaction, RewardWallet
from apps.ugc.models import UGCBookmark, UGCReaction, UGCUserProfile, UserNewsSubmission


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    cache.clear()


@pytest.fixture
def user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='deleteme@example.com',
        password='StrongPass123!',
        full_name='Delete Me',
    )


@pytest.fixture
def admin_user(db, django_user_model):
    admin = django_user_model.objects.create_user(
        email='admin@example.com',
        password='StrongPass123!',
        full_name='Admin',
    )
    admin.is_admin = True
    admin.save(update_fields=['is_admin'])
    return admin


def auth_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


DELETION_URL = '/api/v1/auth/account/deletion-request/'
ADMIN_URL = '/admin/api/users/deletion-requests/'
PUBLIC_PAGE_URL = '/account-deletion/'
PUBLIC_START_URL = '/account-deletion/request/'
PUBLIC_VERIFY_URL = '/account-deletion/verify/'


# ── User-facing flow ──────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_user_can_raise_and_read_deletion_request(user):
    client = auth_client(user)

    response = client.post(
        DELETION_URL,
        {'reason': 'privacy', 'notes': 'Please remove my data.', 'confirm': True},
        format='json',
    )
    assert response.status_code == 201, response.content
    body = response.json()['data']
    assert body['status'] == 'pending'
    assert body['reason'] == 'privacy'

    status_response = client.get(DELETION_URL)
    assert status_response.status_code == 200
    assert status_response.json()['data']['id'] == body['id']


@pytest.mark.django_db
def test_confirm_flag_is_required(user):
    response = auth_client(user).post(
        DELETION_URL, {'reason': 'privacy', 'confirm': False}, format='json'
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_duplicate_pending_request_is_rejected(user):
    client = auth_client(user)
    first = client.post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json')
    assert first.status_code == 201

    second = client.post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json')
    assert second.status_code == 400
    assert AccountDeletionRequest.objects.filter(user=user).count() == 1


@pytest.mark.django_db
def test_user_can_cancel_pending_request(user):
    client = auth_client(user)
    client.post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json')

    response = client.delete(DELETION_URL)
    assert response.status_code == 200
    assert response.json()['data']['status'] == 'cancelled'

    # Cancelling frees the user to raise a fresh request.
    assert client.post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json').status_code == 201


@pytest.mark.django_db
def test_anonymous_user_cannot_request_deletion():
    assert APIClient().post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json').status_code == 401


@pytest.mark.django_db
def test_admin_account_cannot_be_deleted_through_this_flow(admin_user):
    response = auth_client(admin_user).post(
        DELETION_URL, {'reason': 'other', 'confirm': True}, format='json'
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_public_account_deletion_page_is_accessible():
    response = APIClient().get(PUBLIC_PAGE_URL)

    assert response.status_code == 200
    content = response.content.decode('utf-8')
    assert 'Vaaradhi Telugu News' in content
    assert 'Delete Your Vaaradhi Account' in content


@pytest.mark.django_db
def test_public_web_flow_verifies_email_before_creating_request(settings, user):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.DEFAULT_FROM_EMAIL = 'noreply@example.com'
    client = APIClient()

    start_response = client.post(
        PUBLIC_START_URL,
        {
            'email': user.email,
            'reason': 'privacy',
            'notes': 'Submitted from public deletion page.',
            'confirm': True,
        },
        format='json',
    )

    assert start_response.status_code == 200, start_response.content
    start_data = start_response.json()['data']
    assert start_data['request_token']
    assert start_data['masked_email'].endswith('@example.com')
    assert AccountDeletionRequest.objects.filter(user=user).count() == 0
    assert len(mail.outbox) == 1

    code = re.search(r'(\d{6})', mail.outbox[0].body).group(1)
    verify_response = client.post(
        PUBLIC_VERIFY_URL,
        {'request_token': start_data['request_token'], 'verification_code': code},
        format='json',
    )

    assert verify_response.status_code == 201, verify_response.content
    data = verify_response.json()['data']
    assert data['status'] == 'pending'
    assert data['reason'] == 'privacy'
    assert AccountDeletionRequest.objects.filter(user=user, status='pending').exists()


@pytest.mark.django_db
def test_public_web_flow_rejects_invalid_code(settings, user):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.DEFAULT_FROM_EMAIL = 'noreply@example.com'
    client = APIClient()

    start_response = client.post(
        PUBLIC_START_URL,
        {'email': user.email, 'reason': 'other', 'confirm': True},
        format='json',
    )

    assert start_response.status_code == 200
    request_token = start_response.json()['data']['request_token']
    verify_response = client.post(
        PUBLIC_VERIFY_URL,
        {'request_token': request_token, 'verification_code': '000000'},
        format='json',
    )

    assert verify_response.status_code == 400
    assert verify_response.json()['errors']['message'] == 'Invalid verification code.'
    assert not AccountDeletionRequest.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_public_web_flow_can_start_from_verified_mobile(settings, user):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.DEFAULT_FROM_EMAIL = 'noreply@example.com'
    UGCUserProfile.objects.create(user=user, verified_mobile='9876543210')

    response = APIClient().post(
        PUBLIC_START_URL,
        {'mobile': '9876543210', 'reason': 'other', 'confirm': True},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert response.json()['data']['request_token']
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]


@pytest.mark.django_db
def test_public_web_flow_does_not_reveal_missing_account(settings):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

    response = APIClient().post(
        PUBLIC_START_URL,
        {'email': 'missing@example.com', 'reason': 'privacy', 'confirm': True},
        format='json',
    )

    assert response.status_code == 200
    data = response.json()['data']
    assert data['request_token']
    assert data['masked_email'].endswith('@example.com')
    assert len(mail.outbox) == 0

    verify_response = APIClient().post(
        PUBLIC_VERIFY_URL,
        {'request_token': data['request_token'], 'verification_code': '000000'},
        format='json',
    )
    assert verify_response.status_code == 400
    assert verify_response.json()['errors']['message'] == 'Invalid verification code.'


# ── Admin review ──────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_public_web_flow_does_not_reveal_email_delivery_failure(settings, user, monkeypatch):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

    def fail_delivery(*args, **kwargs):
        raise RuntimeError('SMTP unavailable')

    monkeypatch.setattr('apps.accounts.public_views.send_mail', fail_delivery)
    response = APIClient().post(
        PUBLIC_START_URL,
        {'email': user.email, 'reason': 'privacy', 'confirm': True},
        format='json',
    )

    assert response.status_code == 200
    assert response.json()['data']['request_token']


@pytest.mark.django_db
def test_non_admin_cannot_reach_admin_queue(user):
    assert auth_client(user).get(ADMIN_URL).status_code == 403


@pytest.mark.django_db
def test_admin_can_list_and_filter_queue(user, admin_user):
    auth_client(user).post(DELETION_URL, {'reason': 'privacy', 'confirm': True}, format='json')

    response = auth_client(admin_user).get(ADMIN_URL, {'status': 'pending'})
    assert response.status_code == 200
    rows = response.json()['data']
    assert len(rows) == 1
    assert rows[0]['user_email'] == user.email
    assert rows[0]['account_active'] is True


@pytest.mark.django_db
def test_admin_reject_keeps_account_intact(user, admin_user):
    auth_client(user).post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json')
    deletion_request = AccountDeletionRequest.objects.get(user=user)

    response = auth_client(admin_user).post(
        f'{ADMIN_URL}{deletion_request.id}/reject/',
        {'admin_notes': 'Contacted user, resolved.'},
        format='json',
    )
    assert response.status_code == 200
    assert response.json()['data']['status'] == 'rejected'

    user.refresh_from_db()
    assert user.is_active is True
    assert user.email == 'deleteme@example.com'


@pytest.mark.django_db
def test_admin_approve_purges_personal_data_and_anonymises_account(user, admin_user):
    DeviceSession.objects.create(
        user=user, device_id='device-1', refresh_token_jti='jti-1', fcm_token='fcm-1'
    )
    GuestDeviceSession.objects.create(
        owner=user,
        device_id='device-1',
        fcm_token='fcm-1',
        secret_hash='old-secret-hash',
    )
    UGCUserProfile.objects.create(user=user, verified_mobile='9876543210')
    submission = UserNewsSubmission.objects.create(
        user=user, mobile='9876543210', title='Local story', description='body',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat=17.385, location_lon=78.486,
        status=UserNewsSubmission.Status.APPROVED,
    )
    UGCReaction.objects.create(
        submission=submission,
        user=user,
        reaction_type=UGCReaction.ReactionType.LIKE,
    )
    UGCBookmark.objects.create(submission=submission, user=user)
    original_email = user.email

    auth_client(user).post(DELETION_URL, {'reason': 'privacy', 'confirm': True}, format='json')
    deletion_request = AccountDeletionRequest.objects.get(user=user)

    response = auth_client(admin_user).post(
        f'{ADMIN_URL}{deletion_request.id}/approve/',
        {'admin_notes': 'Verified and deleted.'},
        format='json',
    )
    assert response.status_code == 200, response.content
    payload = response.json()['data']
    assert payload['status'] == 'approved'
    assert payload['executed_at']

    # Account is unusable and stripped of identity.
    user.refresh_from_db()
    assert user.is_active is False
    assert user.email != original_email
    assert user.email.endswith('@deleted.invalid')
    assert user.full_name == ''
    assert user.has_usable_password() is False

    # Personal/behavioural data gone.
    assert DeviceSession.objects.filter(user=user).count() == 0
    assert GuestDeviceSession.objects.filter(device_id='device-1').count() == 0
    assert UGCUserProfile.objects.filter(user=user).count() == 0
    assert UGCReaction.objects.filter(user=user).count() == 0
    assert UGCBookmark.objects.filter(user=user).count() == 0

    # Published content retained, but the phone number on it is scrubbed.
    submission.refresh_from_db()
    assert submission.mobile == ''
    assert UserNewsSubmission.objects.filter(id=submission.id).exists()

    # Audit row survives with the email masked.
    deletion_request.refresh_from_db()
    assert deletion_request.user_email != original_email
    assert '*' in deletion_request.user_email
    assert deletion_request.purge_summary['device_sessions'] >= 1
    assert deletion_request.purge_summary['ugc_reactions'] >= 1
    assert deletion_request.purge_summary['ugc_bookmarks'] >= 1


@pytest.mark.django_db
def test_approve_succeeds_for_user_with_reward_ledger(user, admin_user):
    """Regression: RewardTransaction.wallet is PROTECT while RewardWallet.user is
    CASCADE, so a plain User.delete() raises ProtectedError here."""
    wallet = RewardWallet.objects.create(user=user, available_coins=5, lifetime_earned_coins=5)
    RewardTransaction.objects.create(
        user=user,
        wallet=wallet,
        transaction_type=RewardTransaction.TransactionType.EARN_APPROVED_UGC_MEDIA,
        coins=5,
        idempotency_key='reward:test:1',
    )

    auth_client(user).post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json')
    deletion_request = AccountDeletionRequest.objects.get(user=user)

    response = auth_client(admin_user).post(
        f'{ADMIN_URL}{deletion_request.id}/approve/', {}, format='json'
    )
    assert response.status_code == 200, response.content

    # Financial ledger is retained for audit.
    assert RewardTransaction.objects.filter(wallet=wallet).count() == 1
    user.refresh_from_db()
    assert user.is_active is False


@pytest.mark.django_db
def test_approving_twice_is_rejected(user, admin_user):
    auth_client(user).post(DELETION_URL, {'reason': 'other', 'confirm': True}, format='json')
    deletion_request = AccountDeletionRequest.objects.get(user=user)
    admin_client = auth_client(admin_user)

    assert admin_client.post(f'{ADMIN_URL}{deletion_request.id}/approve/', {}, format='json').status_code == 200
    assert admin_client.post(f'{ADMIN_URL}{deletion_request.id}/approve/', {}, format='json').status_code == 400

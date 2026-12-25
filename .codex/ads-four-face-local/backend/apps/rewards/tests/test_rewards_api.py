from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.rewards.models import RewardPayoutRequest, RewardSetting, RewardTransaction, RewardWallet
from apps.rewards.services import RewardService
from apps.ugc.models import UserNewsSubmission
from apps.ugc.services.moderation_service import ModerationService


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.fixture
def reporter(db):
    return get_user_model().objects.create_user(
        email='reward-reporter@example.com',
        password='pass12345',
        full_name='Reward Reporter',
    )


@pytest.fixture
def other_user(db):
    return get_user_model().objects.create_user(
        email='reward-other@example.com',
        password='pass12345',
        full_name='Other User',
    )


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='reward-admin@example.com',
        password='pass12345',
        full_name='Reward Admin',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )


@pytest.fixture(autouse=True)
def reward_setting(db):
    return RewardSetting.objects.create(
        coin_value_rupees='5.00',
        coins_per_approved_media_submission=1,
        minimum_withdrawal_coins=1,
        is_active=True,
    )


def _submission(user, **overrides):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile=overrides.pop('mobile', '9876543210'),
        title=overrides.pop('title', 'Reward media story'),
        description=overrides.pop('description', 'Media evidence from reporter.'),
        category=overrides.pop('category', 'local'),
        content_type=overrides.pop('content_type', UserNewsSubmission.ContentType.IMAGE),
        media_type=overrides.pop('media_type', UserNewsSubmission.MediaType.IMAGE),
        media_url=overrides.pop('media_url', 'https://cdn.varadhi.example.com/ugc/story.jpg'),
        thumbnail_url=overrides.pop('thumbnail_url', ''),
        location_lat=overrides.pop('location_lat', '17.385044'),
        location_lon=overrides.pop('location_lon', '78.486671'),
        district=overrides.pop('district', 'Suryapet'),
        state=overrides.pop('state', 'Telangana'),
        status=overrides.pop('status', UserNewsSubmission.Status.PENDING_REVIEW),
        mobile_verified=True,
        created_at=timezone.now() - timedelta(minutes=1),
        **overrides,
    )


@pytest.mark.django_db
def test_wallet_auto_created(reporter):
    wallet = RewardService.get_or_create_wallet(reporter)

    assert wallet.user == reporter
    assert wallet.available_coins == 0


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=False)
def test_admin_approve_image_ugc_awards_one_coin(reporter, admin_user):
    submission = _submission(reporter, content_type=UserNewsSubmission.ContentType.IMAGE, media_type=UserNewsSubmission.MediaType.IMAGE)

    response = _client_for(admin_user).post(f'/admin/api/ugc/submissions/{submission.id}/approve/', {'notes': 'Verified'}, format='json')

    assert response.status_code == 200, response.content
    wallet = RewardWallet.objects.get(user=reporter)
    assert wallet.available_coins == 1
    assert wallet.lifetime_earned_coins == 1
    tx = RewardTransaction.objects.get(user=reporter)
    assert tx.transaction_type == RewardTransaction.TransactionType.EARN_APPROVED_UGC_MEDIA
    assert tx.idempotency_key == f'reward:ugc_approved_media:{submission.id}'


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=False)
def test_admin_approve_video_ugc_awards_one_coin(reporter, admin_user):
    submission = _submission(
        reporter,
        content_type=UserNewsSubmission.ContentType.VIDEO,
        media_type=UserNewsSubmission.MediaType.VIDEO,
        media_url='https://cdn.varadhi.example.com/ugc/story.mp4',
    )

    updated = ModerationService.approve(submission, admin_user=admin_user)

    assert updated.status == UserNewsSubmission.Status.APPROVED
    assert RewardWallet.objects.get(user=reporter).available_coins == 1


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=False)
def test_text_only_ugc_does_not_award_coin(reporter, admin_user):
    submission = _submission(
        reporter,
        content_type=UserNewsSubmission.ContentType.TEXT,
        media_type='',
        media_url='',
    )

    ModerationService.approve(submission, admin_user=admin_user)

    assert RewardWallet.objects.filter(user=reporter).count() == 0
    assert RewardTransaction.objects.count() == 0


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=False)
def test_text_content_with_media_url_does_not_award_coin(reporter, admin_user):
    submission = _submission(
        reporter,
        content_type=UserNewsSubmission.ContentType.TEXT,
        media_type='',
        media_url='https://cdn.varadhi.example.com/ugc/ignored.jpg',
    )

    ModerationService.approve(submission, admin_user=admin_user)

    assert RewardWallet.objects.filter(user=reporter).count() == 0
    assert RewardTransaction.objects.count() == 0


@pytest.mark.django_db
@override_settings(UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL=False)
def test_duplicate_reward_idempotency_does_not_duplicate_coins(reporter, admin_user):
    submission = _submission(reporter)

    ModerationService.approve(submission, admin_user=admin_user)
    RewardService.award_ugc_approval_reward(submission, approved_by=admin_user)

    wallet = RewardWallet.objects.get(user=reporter)
    assert wallet.available_coins == 1
    assert RewardTransaction.objects.filter(transaction_type=RewardTransaction.TransactionType.EARN_APPROVED_UGC_MEDIA).count() == 1


@pytest.mark.django_db
def test_wallet_summary_and_transaction_history(reporter):
    RewardService.admin_adjust_wallet(reporter, 2, 'seed balance', admin_user=None)
    client = _client_for(reporter)

    wallet_response = client.get('/api/v1/rewards/wallet/')
    tx_response = client.get('/api/v1/rewards/transactions/')

    assert wallet_response.status_code == 200
    assert wallet_response.json()['data']['available_coins'] == 2
    assert wallet_response.json()['data']['available_value_rupees'] == '10.00'
    assert tx_response.status_code == 200
    assert len(tx_response.json()['data']) == 1


@pytest.mark.django_db
def test_user_creates_payout_request_and_locks_coins(reporter):
    RewardService.admin_adjust_wallet(reporter, 3, 'seed balance', admin_user=None)

    response = _client_for(reporter).post(
        '/api/v1/rewards/payouts/',
        {
            'coins_requested': 2,
            'payout_method': 'PHONEPE',
            'payout_mobile': '9876543210',
            'user_notes': 'Pay PhonePe',
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    wallet = RewardWallet.objects.get(user=reporter)
    assert wallet.available_coins == 1
    assert wallet.locked_coins == 2
    payout = RewardPayoutRequest.objects.get(user=reporter)
    assert payout.amount_rupees == 10
    assert RewardTransaction.objects.filter(transaction_type=RewardTransaction.TransactionType.WITHDRAWAL_HOLD).exists()


@pytest.mark.django_db
def test_user_cannot_request_more_coins_than_available(reporter):
    response = _client_for(reporter).post(
        '/api/v1/rewards/payouts/',
        {'coins_requested': 5, 'payout_method': 'UPI', 'payout_upi_id': 'user@upi'},
        format='json',
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_user_cannot_view_another_users_payout(reporter, other_user):
    RewardService.admin_adjust_wallet(other_user, 1, 'seed balance', admin_user=None)
    payout = RewardService.create_payout_request(other_user, 1, 'UPI', payout_upi_id='other@upi')

    response = _client_for(reporter).get(f'/api/v1/rewards/payouts/{payout.id}/')

    assert response.status_code == 404


@pytest.mark.django_db
def test_admin_can_list_and_mark_payout_paid(reporter, admin_user):
    RewardService.admin_adjust_wallet(reporter, 2, 'seed balance', admin_user)
    payout = RewardService.create_payout_request(reporter, 2, 'PHONEPE', payout_mobile='9876543210')
    admin_client = _client_for(admin_user)

    list_response = admin_client.get('/api/v1/rewards/admin/payouts/?status=PENDING')
    paid_response = admin_client.post(
        f'/api/v1/rewards/admin/payouts/{payout.id}/mark-paid/',
        {'payment_reference': 'PHONEPE-TXN-12345', 'admin_notes': 'Paid manually'},
        format='json',
    )

    assert list_response.status_code == 200
    assert len(list_response.json()['data']) == 1
    assert paid_response.status_code == 200, paid_response.content
    wallet = RewardWallet.objects.get(user=reporter)
    assert wallet.locked_coins == 0
    assert wallet.redeemed_coins == 2
    payout.refresh_from_db()
    assert payout.status == RewardPayoutRequest.Status.PAID
    assert payout.payment_reference == 'PHONEPE-TXN-12345'


@pytest.mark.django_db
def test_admin_can_reject_payout_and_release_coins(reporter, admin_user):
    RewardService.admin_adjust_wallet(reporter, 2, 'seed balance', admin_user)
    payout = RewardService.create_payout_request(reporter, 2, 'UPI', payout_upi_id='bad@upi')

    response = _client_for(admin_user).post(
        f'/api/v1/rewards/admin/payouts/{payout.id}/reject/',
        {'admin_notes': 'Invalid UPI ID'},
        format='json',
    )

    assert response.status_code == 200, response.content
    wallet = RewardWallet.objects.get(user=reporter)
    assert wallet.available_coins == 2
    assert wallet.locked_coins == 0
    payout.refresh_from_db()
    assert payout.status == RewardPayoutRequest.Status.REJECTED


@pytest.mark.django_db
def test_admin_adjustment_credit_and_debit(reporter, admin_user):
    client = _client_for(admin_user)

    detail = client.get(f'/api/v1/rewards/admin/wallets/{reporter.id}/')
    credit = client.post(f'/api/v1/rewards/admin/wallets/{reporter.id}/adjust/', {'coins': 3, 'reason': 'Manual correction'}, format='json')
    debit = client.post(f'/api/v1/rewards/admin/wallets/{reporter.id}/adjust/', {'coins': -1, 'reason': 'Correction debit'}, format='json')

    assert detail.status_code == 200, detail.content
    assert credit.status_code == 201, credit.content
    assert debit.status_code == 201, debit.content
    assert RewardWallet.objects.get(user=reporter).available_coins == 2


@pytest.mark.django_db
def test_admin_adjust_route_is_post_only(reporter, admin_user):
    client = _client_for(admin_user)
    url = f'/api/v1/rewards/admin/wallets/{reporter.id}/adjust/'

    assert client.get(url).status_code == 405
    assert client.patch(url, {'coins': 1, 'reason': 'wrong method'}, format='json').status_code == 405
    assert client.delete(url).status_code == 405


@pytest.mark.django_db
def test_admin_debit_cannot_make_balance_negative(reporter, admin_user):
    response = _client_for(admin_user).post(
        f'/api/v1/rewards/admin/wallets/{reporter.id}/adjust/',
        {'coins': -1, 'reason': 'Bad debit'},
        format='json',
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_non_admin_cannot_access_admin_reward_apis(reporter):
    response = _client_for(reporter).get('/api/v1/rewards/admin/dashboard/')

    assert response.status_code == 403


@pytest.mark.django_db
def test_admin_can_update_reward_settings(admin_user):
    response = _client_for(admin_user).patch(
        '/api/v1/rewards/admin/settings/',
        {'coin_value_rupees': '6.00', 'minimum_withdrawal_coins': 2},
        format='json',
    )

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['coin_value_rupees'] == '6.00'
    assert data['minimum_withdrawal_coins'] == 2

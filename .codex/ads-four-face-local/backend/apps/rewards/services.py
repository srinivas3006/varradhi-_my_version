from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.rewards.models import RewardPayoutRequest, RewardSetting, RewardTransaction, RewardWallet


class RewardService:
    MEDIA_TYPES = {'IMAGE', 'VIDEO', 'SHORT_VIDEO'}
    MEDIA_CONTENT_TYPES = {'IMAGE', 'VIDEO'}

    @staticmethod
    def get_active_reward_setting() -> RewardSetting:
        setting = RewardSetting.objects.filter(is_active=True).order_by('-updated_at').first()
        if setting:
            return setting
        return RewardSetting.objects.create(
            coin_value_rupees=Decimal('5.00'),
            coins_per_approved_media_submission=1,
            minimum_withdrawal_coins=1,
            is_active=True,
        )

    @staticmethod
    def get_or_create_wallet(user) -> RewardWallet:
        wallet, _created = RewardWallet.objects.get_or_create(user=user)
        return wallet

    @staticmethod
    def wallet_summary(user) -> dict:
        setting = RewardService.get_active_reward_setting()
        wallet = RewardService.get_or_create_wallet(user)
        return {
            'available_coins': wallet.available_coins,
            'locked_coins': wallet.locked_coins,
            'redeemed_coins': wallet.redeemed_coins,
            'lifetime_earned_coins': wallet.lifetime_earned_coins,
            'coin_value_rupees': setting.coin_value_rupees,
            'available_value_rupees': Decimal(wallet.available_coins) * setting.coin_value_rupees,
            'minimum_withdrawal_coins': setting.minimum_withdrawal_coins,
        }

    @staticmethod
    def award_ugc_approval_reward(submission, approved_by=None):
        if not getattr(submission, 'user_id', None):
            return None
        if not RewardService._submission_has_rewardable_media(submission):
            return None
        setting = RewardService.get_active_reward_setting()
        coins = int(setting.coins_per_approved_media_submission)
        if coins <= 0:
            return None
        idempotency_key = f'reward:ugc_approved_media:{submission.id}'

        with transaction.atomic():
            wallet, _created = RewardWallet.objects.select_for_update().get_or_create(user=submission.user)
            if RewardTransaction.objects.filter(idempotency_key=idempotency_key).exists():
                return None
            wallet.available_coins += coins
            wallet.lifetime_earned_coins += coins
            wallet.lifetime_earned_value_rupees += Decimal(coins) * setting.coin_value_rupees
            wallet.save(update_fields=[
                'available_coins',
                'lifetime_earned_coins',
                'lifetime_earned_value_rupees',
                'updated_at',
            ])
            try:
                return RewardTransaction.objects.create(
                    user=submission.user,
                    wallet=wallet,
                    transaction_type=RewardTransaction.TransactionType.EARN_APPROVED_UGC_MEDIA,
                    coins=coins,
                    value_rupees=Decimal(coins) * setting.coin_value_rupees,
                    source_app='ugc',
                    source_model=submission.__class__.__name__,
                    source_object_id=str(submission.id),
                    idempotency_key=idempotency_key,
                    metadata={'submission_title': submission.title, 'media_type': submission.media_type},
                    created_by=approved_by if getattr(approved_by, 'is_authenticated', True) else None,
                )
            except IntegrityError:
                return None

    @staticmethod
    def create_payout_request(user, coins, payout_method, payout_mobile=None, payout_upi_id=None, user_notes='', payout_account_name=''):
        coins = int(coins)
        setting = RewardService.get_active_reward_setting()
        if coins < int(setting.minimum_withdrawal_coins):
            raise ValidationError({'coins_requested': f'Minimum withdrawal is {setting.minimum_withdrawal_coins} coins.'})
        if not (payout_mobile or payout_upi_id or payout_account_name):
            raise ValidationError({'payout_contact': 'Provide payout mobile, UPI ID, or account name.'})

        with transaction.atomic():
            wallet, _created = RewardWallet.objects.select_for_update().get_or_create(user=user)
            if coins > wallet.available_coins:
                raise ValidationError({'coins_requested': 'Insufficient available coins.'})
            wallet.available_coins -= coins
            wallet.locked_coins += coins
            wallet.save(update_fields=['available_coins', 'locked_coins', 'updated_at'])
            amount = Decimal(coins) * setting.coin_value_rupees
            payout = RewardPayoutRequest.objects.create(
                user=user,
                wallet=wallet,
                coins_requested=coins,
                coin_value_rupees=setting.coin_value_rupees,
                amount_rupees=amount,
                payout_method=payout_method,
                payout_mobile=payout_mobile or '',
                payout_upi_id=payout_upi_id or '',
                payout_account_name=payout_account_name or '',
                user_notes=user_notes or '',
            )
            RewardTransaction.objects.create(
                user=user,
                wallet=wallet,
                transaction_type=RewardTransaction.TransactionType.WITHDRAWAL_HOLD,
                coins=-coins,
                value_rupees=amount,
                source_app='rewards',
                source_model='RewardPayoutRequest',
                source_object_id=str(payout.id),
                idempotency_key=f'reward:payout_hold:{payout.id}',
                metadata={'payout_method': payout_method},
                created_by=user,
            )
            return payout

    @staticmethod
    def mark_payout_paid(payout, admin_user, payment_reference, notes=''):
        payment_reference = (payment_reference or '').strip()
        if not payment_reference:
            raise ValidationError({'payment_reference': 'Payment reference is required.'})
        with transaction.atomic():
            payout = RewardPayoutRequest.objects.select_for_update().select_related('wallet', 'user').get(id=payout.id)
            if payout.status == RewardPayoutRequest.Status.PAID:
                return payout
            if payout.status not in {RewardPayoutRequest.Status.PENDING, RewardPayoutRequest.Status.APPROVED}:
                raise ValidationError({'status': 'Only pending or approved payouts can be marked paid.'})
            wallet = RewardWallet.objects.select_for_update().get(user=payout.user)
            if wallet.locked_coins < payout.coins_requested:
                raise ValidationError({'locked_coins': 'Wallet locked balance is lower than payout request.'})
            wallet.locked_coins -= payout.coins_requested
            wallet.redeemed_coins += payout.coins_requested
            wallet.save(update_fields=['locked_coins', 'redeemed_coins', 'updated_at'])
            now = timezone.now()
            payout.status = RewardPayoutRequest.Status.PAID
            payout.payment_reference = payment_reference
            payout.admin_notes = notes or payout.admin_notes
            payout.processed_by = admin_user
            payout.paid_at = now
            payout.approved_at = payout.approved_at or now
            payout.save(update_fields=['status', 'payment_reference', 'admin_notes', 'processed_by', 'paid_at', 'approved_at', 'updated_at'])
            RewardTransaction.objects.get_or_create(
                idempotency_key=f'reward:payout_paid:{payout.id}',
                defaults={
                    'user': payout.user,
                    'wallet': wallet,
                    'transaction_type': RewardTransaction.TransactionType.WITHDRAWAL_PAID,
                    'coins': -payout.coins_requested,
                    'value_rupees': payout.amount_rupees,
                    'source_app': 'rewards',
                    'source_model': 'RewardPayoutRequest',
                    'source_object_id': str(payout.id),
                    'metadata': {'payment_reference': payment_reference},
                    'created_by': admin_user,
                },
            )
            return payout

    @staticmethod
    def reject_payout(payout, admin_user, notes=''):
        with transaction.atomic():
            payout = RewardPayoutRequest.objects.select_for_update().select_related('wallet', 'user').get(id=payout.id)
            if payout.status in {RewardPayoutRequest.Status.REJECTED, RewardPayoutRequest.Status.CANCELLED}:
                return payout
            if payout.status == RewardPayoutRequest.Status.PAID:
                raise ValidationError({'status': 'Paid payouts cannot be rejected.'})
            wallet = RewardWallet.objects.select_for_update().get(user=payout.user)
            if wallet.locked_coins < payout.coins_requested:
                raise ValidationError({'locked_coins': 'Wallet locked balance is lower than payout request.'})
            wallet.locked_coins -= payout.coins_requested
            wallet.available_coins += payout.coins_requested
            wallet.save(update_fields=['locked_coins', 'available_coins', 'updated_at'])
            payout.status = RewardPayoutRequest.Status.REJECTED
            payout.admin_notes = notes or payout.admin_notes
            payout.processed_by = admin_user
            payout.rejected_at = timezone.now()
            payout.save(update_fields=['status', 'admin_notes', 'processed_by', 'rejected_at', 'updated_at'])
            RewardTransaction.objects.get_or_create(
                idempotency_key=f'reward:payout_release:{payout.id}',
                defaults={
                    'user': payout.user,
                    'wallet': wallet,
                    'transaction_type': RewardTransaction.TransactionType.WITHDRAWAL_RELEASE,
                    'coins': payout.coins_requested,
                    'value_rupees': payout.amount_rupees,
                    'source_app': 'rewards',
                    'source_model': 'RewardPayoutRequest',
                    'source_object_id': str(payout.id),
                    'metadata': {'reason': notes or ''},
                    'created_by': admin_user,
                },
            )
            return payout

    @staticmethod
    def admin_adjust_wallet(user, coins, reason, admin_user):
        coins = int(coins)
        reason = (reason or '').strip()
        if coins == 0:
            raise ValidationError({'coins': 'Adjustment cannot be zero.'})
        if not reason:
            raise ValidationError({'reason': 'Reason is required.'})
        setting = RewardService.get_active_reward_setting()
        with transaction.atomic():
            wallet, _created = RewardWallet.objects.select_for_update().get_or_create(user=user)
            if coins < 0 and abs(coins) > wallet.available_coins:
                raise ValidationError({'coins': 'Debit cannot exceed available coins.'})
            wallet.available_coins += coins
            if coins > 0:
                wallet.lifetime_earned_coins += coins
                wallet.lifetime_earned_value_rupees += Decimal(coins) * setting.coin_value_rupees
            wallet.save(update_fields=[
                'available_coins',
                'lifetime_earned_coins',
                'lifetime_earned_value_rupees',
                'updated_at',
            ])
            tx_type = RewardTransaction.TransactionType.ADMIN_CREDIT if coins > 0 else RewardTransaction.TransactionType.ADMIN_DEBIT
            return RewardTransaction.objects.create(
                user=user,
                wallet=wallet,
                transaction_type=tx_type,
                coins=coins,
                value_rupees=Decimal(abs(coins)) * setting.coin_value_rupees,
                source_app='rewards',
                source_model='RewardWallet',
                source_object_id=str(user.id),
                idempotency_key=f'reward:admin_adjust:{user.id}:{timezone.now().timestamp()}',
                metadata={'reason': reason},
                created_by=admin_user,
            )

    @staticmethod
    def dashboard() -> dict:
        wallet_totals = RewardWallet.objects.aggregate(
            total_available=Sum('available_coins'),
            total_locked=Sum('locked_coins'),
            total_redeemed=Sum('redeemed_coins'),
            total_lifetime=Sum('lifetime_earned_coins'),
        )
        pending = RewardPayoutRequest.objects.filter(status=RewardPayoutRequest.Status.PENDING)
        paid = RewardPayoutRequest.objects.filter(status=RewardPayoutRequest.Status.PAID)
        return {
            'total_wallets': RewardWallet.objects.count(),
            'total_coins_available': wallet_totals['total_available'] or 0,
            'total_coins_locked': wallet_totals['total_locked'] or 0,
            'total_coins_redeemed': wallet_totals['total_redeemed'] or 0,
            'total_pending_payouts': pending.count(),
            'total_pending_payout_amount': pending.aggregate(total=Sum('amount_rupees'))['total'] or Decimal('0.00'),
            'total_paid_payout_amount': paid.aggregate(total=Sum('amount_rupees'))['total'] or Decimal('0.00'),
            'total_lifetime_earned_coins': wallet_totals['total_lifetime'] or 0,
        }

    @staticmethod
    def _submission_has_rewardable_media(submission) -> bool:
        return (
            getattr(submission, 'media_type', '') in RewardService.MEDIA_TYPES
            or getattr(submission, 'content_type', '') in RewardService.MEDIA_CONTENT_TYPES
        )


def get_user_by_id(user_id):
    return get_user_model().objects.get(id=user_id)

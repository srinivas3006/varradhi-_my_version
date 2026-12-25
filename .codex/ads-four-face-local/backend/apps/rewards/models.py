import uuid

from django.conf import settings
from django.db import models


class RewardSetting(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    coin_value_rupees = models.DecimalField(max_digits=10, decimal_places=2, default=5)
    coins_per_approved_media_submission = models.PositiveIntegerField(default=1)
    minimum_withdrawal_coins = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'reward_settings'
        ordering = ['-is_active', '-updated_at']
        indexes = [models.Index(fields=['is_active', 'updated_at'])]

    def __str__(self):
        return f'{self.coin_value_rupees} INR/coin'


class RewardWallet(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True, related_name='reward_wallet')
    available_coins = models.PositiveIntegerField(default=0)
    locked_coins = models.PositiveIntegerField(default=0)
    redeemed_coins = models.PositiveIntegerField(default=0)
    lifetime_earned_coins = models.PositiveIntegerField(default=0)
    lifetime_earned_value_rupees = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'reward_wallets'
        indexes = [
            models.Index(fields=['available_coins']),
            models.Index(fields=['locked_coins']),
            models.Index(fields=['redeemed_coins']),
        ]

    def __str__(self):
        return f'{self.user_id}: {self.available_coins} available'


class RewardTransaction(models.Model):
    class TransactionType(models.TextChoices):
        EARN_APPROVED_UGC_MEDIA = 'EARN_APPROVED_UGC_MEDIA', 'Earn approved UGC media'
        WITHDRAWAL_HOLD = 'WITHDRAWAL_HOLD', 'Withdrawal hold'
        WITHDRAWAL_RELEASE = 'WITHDRAWAL_RELEASE', 'Withdrawal release'
        WITHDRAWAL_PAID = 'WITHDRAWAL_PAID', 'Withdrawal paid'
        ADMIN_CREDIT = 'ADMIN_CREDIT', 'Admin credit'
        ADMIN_DEBIT = 'ADMIN_DEBIT', 'Admin debit'

    class Status(models.TextChoices):
        SUCCESS = 'SUCCESS', 'Success'
        REVERSED = 'REVERSED', 'Reversed'
        FAILED = 'FAILED', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reward_transactions')
    wallet = models.ForeignKey(RewardWallet, on_delete=models.PROTECT, related_name='transactions')
    transaction_type = models.CharField(max_length=40, choices=TransactionType.choices, db_index=True)
    coins = models.IntegerField()
    value_rupees = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUCCESS, db_index=True)
    source_app = models.CharField(max_length=50, blank=True)
    source_model = models.CharField(max_length=80, blank=True)
    source_object_id = models.CharField(max_length=80, blank=True, db_index=True)
    idempotency_key = models.CharField(max_length=180, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_reward_transactions',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'reward_transactions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['transaction_type', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]

    def __str__(self):
        return f'{self.transaction_type}: {self.coins} ({self.user_id})'


class RewardPayoutRequest(models.Model):
    class PayoutMethod(models.TextChoices):
        UPI = 'UPI', 'UPI'
        PHONEPE = 'PHONEPE', 'PhonePe'
        BANK = 'BANK', 'Bank'
        CASH = 'CASH', 'Cash'
        OTHER = 'OTHER', 'Other'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        PAID = 'PAID', 'Paid'
        REJECTED = 'REJECTED', 'Rejected'
        CANCELLED = 'CANCELLED', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reward_payouts')
    wallet = models.ForeignKey(RewardWallet, on_delete=models.PROTECT, related_name='payouts')
    coins_requested = models.PositiveIntegerField()
    coin_value_rupees = models.DecimalField(max_digits=10, decimal_places=2)
    amount_rupees = models.DecimalField(max_digits=12, decimal_places=2)
    payout_method = models.CharField(max_length=20, choices=PayoutMethod.choices, db_index=True)
    payout_mobile = models.CharField(max_length=20, blank=True)
    payout_upi_id = models.CharField(max_length=120, blank=True)
    payout_account_name = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    admin_notes = models.TextField(blank=True)
    user_notes = models.TextField(blank=True)
    payment_reference = models.CharField(max_length=150, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True, db_index=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='processed_reward_payouts',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'reward_payout_requests'
        ordering = ['-requested_at']
        indexes = [
            models.Index(fields=['user', 'requested_at']),
            models.Index(fields=['status', 'requested_at']),
            models.Index(fields=['payout_method', 'requested_at']),
        ]

    def __str__(self):
        return f'{self.user_id}: {self.coins_requested} coins ({self.status})'

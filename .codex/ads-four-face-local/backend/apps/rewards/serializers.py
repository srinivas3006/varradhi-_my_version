from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.rewards.models import RewardPayoutRequest, RewardSetting, RewardTransaction, RewardWallet
from apps.rewards.services import RewardService


class RewardWalletSummarySerializer(serializers.Serializer):
    available_coins = serializers.IntegerField()
    locked_coins = serializers.IntegerField()
    redeemed_coins = serializers.IntegerField()
    lifetime_earned_coins = serializers.IntegerField()
    coin_value_rupees = serializers.DecimalField(max_digits=10, decimal_places=2)
    available_value_rupees = serializers.DecimalField(max_digits=12, decimal_places=2)
    minimum_withdrawal_coins = serializers.IntegerField()


class RewardTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RewardTransaction
        fields = [
            'id',
            'transaction_type',
            'coins',
            'value_rupees',
            'status',
            'source_app',
            'source_model',
            'source_object_id',
            'metadata',
            'created_at',
        ]
        read_only_fields = fields


class RewardPayoutRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = RewardPayoutRequest
        fields = [
            'id',
            'coins_requested',
            'coin_value_rupees',
            'amount_rupees',
            'payout_method',
            'payout_mobile',
            'payout_upi_id',
            'payout_account_name',
            'status',
            'user_notes',
            'payment_reference',
            'requested_at',
            'approved_at',
            'paid_at',
            'rejected_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'coin_value_rupees',
            'amount_rupees',
            'status',
            'payment_reference',
            'requested_at',
            'approved_at',
            'paid_at',
            'rejected_at',
            'created_at',
            'updated_at',
        ]


class RewardPayoutCreateSerializer(serializers.Serializer):
    coins_requested = serializers.IntegerField(min_value=1)
    payout_method = serializers.ChoiceField(choices=RewardPayoutRequest.PayoutMethod.choices)
    payout_mobile = serializers.CharField(required=False, allow_blank=True, max_length=20)
    payout_upi_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    payout_account_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    user_notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if not (
            (attrs.get('payout_mobile') or '').strip()
            or (attrs.get('payout_upi_id') or '').strip()
            or (attrs.get('payout_account_name') or '').strip()
        ):
            raise serializers.ValidationError('Provide payout mobile, UPI ID, or account name.')
        return attrs

    def create(self, validated_data):
        user = self.context['request'].user
        return RewardService.create_payout_request(
            user=user,
            coins=validated_data['coins_requested'],
            payout_method=validated_data['payout_method'],
            payout_mobile=(validated_data.get('payout_mobile') or '').strip(),
            payout_upi_id=(validated_data.get('payout_upi_id') or '').strip(),
            payout_account_name=(validated_data.get('payout_account_name') or '').strip(),
            user_notes=(validated_data.get('user_notes') or '').strip(),
        )


class RewardWalletAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source='user.email', read_only=True)
    user_name = serializers.CharField(source='user.full_name', read_only=True)

    class Meta:
        model = RewardWallet
        fields = [
            'user',
            'user_email',
            'user_name',
            'available_coins',
            'locked_coins',
            'redeemed_coins',
            'lifetime_earned_coins',
            'lifetime_earned_value_rupees',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class RewardPayoutAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source='user.email', read_only=True)
    processed_by_email = serializers.EmailField(source='processed_by.email', read_only=True, allow_null=True)

    class Meta:
        model = RewardPayoutRequest
        fields = [
            'id',
            'user',
            'user_email',
            'coins_requested',
            'coin_value_rupees',
            'amount_rupees',
            'payout_method',
            'payout_mobile',
            'payout_upi_id',
            'payout_account_name',
            'status',
            'admin_notes',
            'user_notes',
            'payment_reference',
            'requested_at',
            'approved_at',
            'paid_at',
            'rejected_at',
            'processed_by',
            'processed_by_email',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class RewardTransactionAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source='user.email', read_only=True)
    created_by_email = serializers.EmailField(source='created_by.email', read_only=True, allow_null=True)

    class Meta:
        model = RewardTransaction
        fields = [
            'id',
            'user',
            'user_email',
            'transaction_type',
            'coins',
            'value_rupees',
            'status',
            'source_app',
            'source_model',
            'source_object_id',
            'idempotency_key',
            'metadata',
            'created_by',
            'created_by_email',
            'created_at',
        ]
        read_only_fields = fields


class RewardDashboardSerializer(serializers.Serializer):
    total_wallets = serializers.IntegerField()
    total_coins_available = serializers.IntegerField()
    total_coins_locked = serializers.IntegerField()
    total_coins_redeemed = serializers.IntegerField()
    total_pending_payouts = serializers.IntegerField()
    total_pending_payout_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_paid_payout_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_lifetime_earned_coins = serializers.IntegerField()


class RewardPayoutMarkPaidSerializer(serializers.Serializer):
    payment_reference = serializers.CharField(max_length=150)
    admin_notes = serializers.CharField(required=False, allow_blank=True)


class RewardPayoutRejectSerializer(serializers.Serializer):
    admin_notes = serializers.CharField(required=False, allow_blank=True)


class RewardAdminAdjustmentSerializer(serializers.Serializer):
    coins = serializers.IntegerField()
    reason = serializers.CharField()

    def validate_coins(self, value):
        if value == 0:
            raise serializers.ValidationError('Adjustment cannot be zero.')
        return value


class RewardSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = RewardSetting
        fields = [
            'id',
            'coin_value_rupees',
            'coins_per_approved_media_submission',
            'minimum_withdrawal_coins',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_coin_value_rupees(self, value):
        if value <= Decimal('0'):
            raise serializers.ValidationError('Coin value must be positive.')
        return value


class RewardWalletDetailAdminSerializer(serializers.Serializer):
    wallet = RewardWalletAdminSerializer()
    recent_transactions = RewardTransactionAdminSerializer(many=True)
    payout_summary = serializers.DictField()

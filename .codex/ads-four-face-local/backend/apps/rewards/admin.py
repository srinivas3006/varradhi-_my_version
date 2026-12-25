from django.contrib import admin

from apps.rewards.models import RewardPayoutRequest, RewardSetting, RewardTransaction, RewardWallet


@admin.register(RewardSetting)
class RewardSettingAdmin(admin.ModelAdmin):
    list_display = ('coin_value_rupees', 'coins_per_approved_media_submission', 'minimum_withdrawal_coins', 'is_active', 'updated_at')
    list_filter = ('is_active',)
    ordering = ('-is_active', '-updated_at')


@admin.register(RewardWallet)
class RewardWalletAdmin(admin.ModelAdmin):
    list_display = ('user', 'available_coins', 'locked_coins', 'redeemed_coins', 'lifetime_earned_coins', 'updated_at')
    search_fields = ('user__email', 'user__full_name')
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-updated_at',)
    autocomplete_fields = ('user',)
    list_select_related = ('user',)
    list_per_page = 50
    show_full_result_count = False


@admin.register(RewardTransaction)
class RewardTransactionAdmin(admin.ModelAdmin):
    list_display = ('user', 'transaction_type', 'coins', 'value_rupees', 'source_object_id', 'idempotency_key', 'created_at')
    list_filter = ('transaction_type', 'status', 'source_app')
    search_fields = ('user__email', 'source_object_id', 'idempotency_key')
    readonly_fields = (
        'id',
        'user',
        'wallet',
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
        'created_at',
    )
    ordering = ('-created_at',)
    raw_id_fields = ('user', 'wallet', 'created_by')
    list_select_related = ('user', 'wallet', 'created_by')
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request):
        return bool(request.user and request.user.is_superuser)

    def has_change_permission(self, request, obj=None):
        return bool(request.user and request.user.is_superuser)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RewardPayoutRequest)
class RewardPayoutRequestAdmin(admin.ModelAdmin):
    list_display = ('user', 'coins_requested', 'amount_rupees', 'payout_method', 'payout_mobile', 'payout_upi_id', 'status', 'payment_reference', 'requested_at', 'paid_at')
    list_filter = ('status', 'payout_method', 'requested_at')
    search_fields = ('user__email', 'payout_mobile', 'payout_upi_id', 'payment_reference')
    readonly_fields = (
        'id',
        'user',
        'wallet',
        'coins_requested',
        'coin_value_rupees',
        'amount_rupees',
        'payout_method',
        'payout_mobile',
        'payout_upi_id',
        'payout_account_name',
        'user_notes',
        'requested_at',
        'approved_at',
        'paid_at',
        'rejected_at',
        'processed_by',
        'created_at',
        'updated_at',
    )
    fields = (
        'id',
        'user',
        'wallet',
        'coins_requested',
        'coin_value_rupees',
        'amount_rupees',
        'payout_method',
        'payout_mobile',
        'payout_upi_id',
        'payout_account_name',
        'status',
        'payment_reference',
        'admin_notes',
        'user_notes',
        'requested_at',
        'approved_at',
        'paid_at',
        'rejected_at',
        'processed_by',
        'created_at',
        'updated_at',
    )
    ordering = ('-requested_at',)
    raw_id_fields = ('user', 'wallet', 'processed_by')
    list_select_related = ('user', 'wallet', 'processed_by')
    list_per_page = 50
    show_full_result_count = False

    def save_model(self, request, obj, form, change):
        if change and 'status' in getattr(form, 'changed_data', []):
            from django.utils import timezone
            now = timezone.now()
            obj.processed_by = request.user
            if obj.status == RewardPayoutRequest.Status.APPROVED and not obj.approved_at:
                obj.approved_at = now
            elif obj.status == RewardPayoutRequest.Status.PAID and not obj.paid_at:
                obj.paid_at = now
            elif obj.status == RewardPayoutRequest.Status.REJECTED and not obj.rejected_at:
                obj.rejected_at = now
        super().save_model(request, obj, form, change)

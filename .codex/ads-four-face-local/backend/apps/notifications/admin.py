"""
Notifications admin â€” push notification management and delivery tracking.
"""
import logging
from uuid import UUID

from django import forms
from django.contrib import admin
from django.db import transaction
from django.utils.html import format_html
from django.utils import timezone
from .models import GuestDeviceSession, Notification, NotificationLog, NotificationPreference, NotificationSubscription, UserNotification


logger = logging.getLogger(__name__)


class NotificationAdminForm(forms.ModelForm):
    class Meta:
        model = Notification
        fields = '__all__'

    def clean(self):
        cleaned_data = super().clean()
        target_type = cleaned_data.get('target_type')
        target_data = cleaned_data.get('target_data') or {}
        cleaned_data['target_data'] = target_data

        if not isinstance(target_data, dict):
            self.add_error('target_data', 'Target data must be a JSON object.')
            return cleaned_data

        if target_type == Notification.TargetType.SEGMENT:
            user_ids = target_data.get('user_ids')
            if not isinstance(user_ids, list) or not user_ids:
                self.add_error('target_data', 'Segment targeting requires a non-empty user_ids list.')
            else:
                self._validate_user_ids(user_ids)
        elif target_type == Notification.TargetType.SINGLE:
            user_id = target_data.get('user_id')
            if not user_id:
                self.add_error('target_data', 'Single-user targeting requires user_id.')
            else:
                self._validate_user_ids([user_id])

        scheduled_at = cleaned_data.get('scheduled_at')
        if scheduled_at and scheduled_at <= timezone.now():
            self.add_error('scheduled_at', 'Scheduled time must be in the future.')
        return cleaned_data

    def _validate_user_ids(self, user_ids):
        try:
            for user_id in user_ids:
                UUID(str(user_id))
        except (TypeError, ValueError, AttributeError):
            self.add_error('target_data', 'Every targeted user ID must be a valid UUID.')


class NotificationLogInline(admin.TabularInline):
    """Delivery receipts inside notification detail page."""
    model = NotificationLog
    extra = 0
    readonly_fields = ['fcm_token_short', 'status', 'error_code', 'created_at']
    fields = ['fcm_token_short', 'status', 'error_code', 'created_at']
    can_delete = False
    max_num = 50
    ordering = ['-created_at']

    @admin.display(description='FCM Token (partial)')
    def fcm_token_short(self, obj):
        token = obj.fcm_token
        return f'{token[:12]}...{token[-8:]}' if len(token) > 20 else token

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):

    form = NotificationAdminForm
    list_display = [
        'title', 'notification_type', 'target_type', 'status_badge',
        'total_sent', 'total_failed', 'delivery_rate',
        'scheduled_at', 'sent_at', 'created_by_email', 'created_at',
    ]
    list_filter = [
        'notification_type', 'target_type', 'status',
        ('created_at', admin.DateFieldListFilter),
        ('sent_at', admin.DateFieldListFilter),
    ]
    search_fields = ['title', 'body', 'created_by__email']
    ordering = ['-created_at']
    list_per_page = 30
    list_select_related = ['created_by']
    readonly_fields = [
        'id', 'status', 'total_sent', 'total_failed',
        'fcm_message_id', 'sent_at', 'created_by',
        'created_at', 'updated_at', 'delivery_rate',
    ]
    fieldsets = (
        ('Content', {
            'fields': ('id', 'title', 'body', 'image_url', 'notification_type', 'deep_link'),
        }),
        ('Targeting', {
            'fields': ('target_type', 'target_data'),
            'description': (
                'For SEGMENT: {"user_ids": ["uuid1", "uuid2"]}<br>'
                'For SINGLE: {"user_id": "uuid"}<br>'
                'For ALL: leave empty {}'
            ),
        }),
        ('Scheduling', {
            'fields': ('scheduled_at',),
        }),
        ('Delivery Stats', {
            'fields': (
                'status', 'total_sent', 'total_failed',
                'delivery_rate', 'fcm_message_id', 'sent_at',
            ),
        }),
        ('Meta', {
            'fields': ('created_by', 'created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    inlines = [NotificationLogInline]
    actions = ['resend_failed_notifications']

    immutable_after_dispatch = (
        'title', 'body', 'image_url', 'notification_type', 'deep_link',
        'target_type', 'target_data', 'scheduled_at',
    )

    # â”€â”€ Computed Columns â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.display(description='Status')
    def status_badge(self, obj):
        colors = {
            'pending': '#f39c12',
            'processing': '#3498db',
            'sent': '#27ae60',
            'failed': '#e74c3c',
            'partial': '#e67e22',
        }
        color = colors.get(obj.status, '#888')
        return format_html(
            '<span style="background:{}; color:white; padding:2px 8px; '
            'border-radius:10px; font-size:11px;">{}</span>',
            color, obj.status.upper(),
        )

    @admin.display(description='Delivery Rate')
    def delivery_rate(self, obj):
        total = obj.total_sent + obj.total_failed
        if total == 0:
            return 'â€”'
        rate = round((obj.total_sent / total) * 100, 1)
        color = 'green' if rate >= 90 else 'orange' if rate >= 70 else 'red'
        return format_html(
            '<span style="color:{}; font-weight:bold;">{}%</span>',
            color, rate,
        )

    @admin.display(description='Created By')
    def created_by_email(self, obj):
        return obj.created_by.email if obj.created_by else 'â€”'

    # â”€â”€ Bulk Actions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.action(description='Resend failed notifications')
    def resend_failed_notifications(self, request, queryset):
        from .services import NotificationService
        count = 0
        for notification in queryset.filter(
            status__in=['failed', 'partial', 'no_recipients']
        ):
            from rest_framework.exceptions import ValidationError
            try:
                NotificationService.retry_failed(notification)
            except ValidationError as exc:
                self.message_user(request, str(exc.detail), level='warning')
            else:
                count += 1
        self.message_user(request, f'{count} notification(s) queued for resend.')

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and obj.status != Notification.StatusChoice.PENDING:
            readonly.extend(self.immutable_after_dispatch)
        return readonly

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        if obj.target_data is None:
            obj.target_data = {}
        super().save_model(request, obj, form, change)

        if not change and not obj.scheduled_at:
            notification_id = obj.id

            def enqueue_notification():
                from .services import NotificationService

                try:
                    notification = Notification.objects.get(id=notification_id)
                    NotificationService.send_notification(notification)
                except Exception:
                    Notification.objects.filter(id=notification_id).update(
                        status=Notification.StatusChoice.FAILED,
                    )
                    logger.exception(
                        'Could not enqueue admin-created notification %s.',
                        notification_id,
                    )

            transaction.on_commit(enqueue_notification)

    def has_add_permission(self, request):
        return True


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    exclude = ['fcm_token']

    list_display = [
        'notification_title', 'status_badge',
        'error_code', 'created_at',
    ]
    list_filter = [
        'status',
        ('created_at', admin.DateFieldListFilter),
    ]
    search_fields = ['notification__title', 'error_code', 'fcm_token']
    ordering = ['-created_at']
    readonly_fields = [
        'id', 'notification', 'device_session',
        'token_preview', 'status', 'error_code',
        'error_message', 'created_at',
    ]
    list_per_page = 100
    list_select_related = ['notification']

    @admin.display(description='FCM token (masked)')
    def token_preview(self, obj):
        token = obj.fcm_token or ''
        return f'{token[:8]}...{token[-4:]}' if len(token) > 12 else '***'

    @admin.display(description='Notification')
    def notification_title(self, obj):
        return obj.notification.title[:60]

    @admin.display(description='Status')
    def status_badge(self, obj):
        colors = {
            'success': '#27ae60',
            'failed': '#e74c3c',
            'invalid_token': '#e67e22',
        }
        color = colors.get(obj.status, '#888')
        return format_html(
            '<span style="color:{}; font-weight:bold;">{}</span>',
            color, obj.status.upper(),
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(UserNotification)
class UserNotificationAdmin(admin.ModelAdmin):
    list_display = [
        'notification_title', 'user_email', 'is_read', 'read_at', 'created_at',
    ]
    list_filter = ['is_read', ('created_at', admin.DateFieldListFilter)]
    search_fields = ['notification__title', 'user__email']
    ordering = ['-created_at']
    list_select_related = ['notification', 'user']
    list_per_page = 100
    readonly_fields = [
        'id', 'user', 'notification', 'is_read', 'read_at',
        'created_at', 'updated_at',
    ]

    @admin.display(description='Notification', ordering='notification__title')
    def notification_title(self, obj):
        return obj.notification.title[:80]

    @admin.display(description='User', ordering='user__email')
    def user_email(self, obj):
        return obj.user.email

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj)


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ['user_email', 'enabled', 'breaking_news', 'live_news', 'local_news', 'snoozed_until', 'updated_at']
    list_filter = ['enabled', 'breaking_news', 'live_news', 'local_news', 'sports', 'politics', 'entertainment', 'business']
    search_fields = ['user__email', 'user__full_name']
    ordering = ['-updated_at']
    list_select_related = ['user']
    readonly_fields = ['id', 'created_at', 'updated_at']
    autocomplete_fields = ['user']

    @admin.display(description='User', ordering='user__email')
    def user_email(self, obj):
        return obj.user.email


@admin.register(NotificationSubscription)
class NotificationSubscriptionAdmin(admin.ModelAdmin):
    list_display = ['user_email', 'subscription_type', 'target_type', 'target_name', 'is_active', 'updated_at']
    list_filter = ['subscription_type', 'is_active', 'created_at']
    search_fields = [
        'user__email',
        'user__full_name',
        'state__name_en',
        'district__name_en',
        'subdistrict__name_en',
        'village__name_en',
        'category__name',
        'category__slug',
    ]
    ordering = ['-updated_at']
    list_select_related = ['user', 'state', 'district', 'subdistrict', 'village', 'category']
    readonly_fields = ['id', 'created_at', 'updated_at']
    autocomplete_fields = ['user', 'state', 'district', 'subdistrict', 'village', 'category']
    list_per_page = 50
    show_full_result_count = False

    @admin.display(description='User', ordering='user__email')
    def user_email(self, obj):
        return obj.user.email


@admin.register(GuestDeviceSession)
class GuestDeviceSessionAdmin(admin.ModelAdmin):
    exclude = ['fcm_token', 'secret_hash']
    autocomplete_fields = [
        'owner',
        'canonical_state',
        'canonical_district',
        'canonical_subdistrict',
        'canonical_village',
    ]
    list_display = [
        'device_id',
        'device_type',
        'has_fcm_token',
        'location_state',
        'location_district',
        'location_village',
        'is_active',
        'last_seen_at',
    ]
    list_filter = ['device_type', 'is_active', 'location_state', 'location_district']
    search_fields = ['device_id', 'device_name', 'fcm_token', 'location_state', 'location_district', 'location_village']
    readonly_fields = ['id', 'created_at', 'updated_at', 'last_seen_at']
    ordering = ['-last_seen_at']
    list_per_page = 50
    list_select_related = [
        'owner',
        'canonical_state',
        'canonical_district',
        'canonical_subdistrict',
        'canonical_village',
    ]
    show_full_result_count = False

    @admin.display(boolean=True, description='FCM')
    def has_fcm_token(self, obj):
        return bool(obj.fcm_token)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'owner',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
        )

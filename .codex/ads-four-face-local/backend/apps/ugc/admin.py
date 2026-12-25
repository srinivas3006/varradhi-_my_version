from django.contrib import admin
from django.db.models import Count

from apps.ugc.models import (
    ModerationLog,
    OTPDelivery,
    SubmissionReport,
    UGCBookmark,
    UGCReaction,
    UGCUserProfile,
    UserNewsSubmission,
    UserNewsSubmissionMedia,
    UserOTP,
)
from apps.ugc.services.moderation_service import ModerationService


@admin.register(UserNewsSubmissionMedia)
class UserNewsSubmissionMediaAdmin(admin.ModelAdmin):
    list_display = ('submission', 'media_type', 'sort_order', 'is_primary', 'upload_status', 'validation_status', 'created_at')
    list_filter = ('media_type', 'is_primary', 'upload_status', 'validation_status', 'created_at')
    search_fields = ('submission__title', 'media_url')
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_select_related = ('submission',)


class TrustLevelFilter(admin.SimpleListFilter):
    title = 'trust level'
    parameter_name = 'trust_level'

    def lookups(self, request, model_admin):
        return UGCUserProfile.ReporterLevel.choices

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(user__ugc_profile__reporter_level=self.value())
        return queryset


class BlockedUploaderFilter(admin.SimpleListFilter):
    title = 'blocked uploader'
    parameter_name = 'blocked_uploader'

    def lookups(self, request, model_admin):
        return (('yes', 'Yes'), ('no', 'No'))

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(user__ugc_profile__is_blocked_uploader=True)
        if self.value() == 'no':
            return queryset.exclude(user__ugc_profile__is_blocked_uploader=True)
        return queryset


class ReportCountFilter(admin.SimpleListFilter):
    title = 'report count'
    parameter_name = 'report_count'

    def lookups(self, request, model_admin):
        return (('reported', 'Reported'), ('unreported', 'Unreported'))

    def queryset(self, request, queryset):
        queryset = queryset.annotate(report_total=Count('reports'))
        if self.value() == 'reported':
            return queryset.filter(report_total__gt=0)
        if self.value() == 'unreported':
            return queryset.filter(report_total=0)
        return queryset


@admin.register(UserOTP)
class UserOTPAdmin(admin.ModelAdmin):
    list_display = ('mobile', 'purpose', 'verified', 'attempts', 'expires_at', 'created_at')
    list_filter = ('verified', 'purpose', 'expires_at', 'created_at')
    search_fields = ('mobile',)
    readonly_fields = ('id', 'created_at', 'updated_at')


@admin.register(OTPDelivery)
class OTPDeliveryAdmin(admin.ModelAdmin):
    list_display = ('mobile', 'provider', 'status', 'attempt_count', 'provider_message_id', 'sent_at', 'created_at')
    list_filter = ('provider', 'status', 'created_at', 'sent_at')
    search_fields = ('mobile', 'provider_message_id')
    readonly_fields = ('id', 'otp', 'created_at', 'updated_at')


@admin.register(UserNewsSubmission)
class UserNewsSubmissionAdmin(admin.ModelAdmin):
    list_display = ('title', 'mobile', 'user', 'language', 'status', 'media_type', 'district', 'state', 'canonical_location_display', 'mobile_verified', 'duplicate_flagged', 'report_count', 'created_at')
    list_filter = ('status', 'media_type', 'language', 'mobile_verified', 'duplicate_flagged', TrustLevelFilter, BlockedUploaderFilter, ReportCountFilter, 'created_at')
    search_fields = ('mobile', 'title', 'user__email')
    autocomplete_fields = ['canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village']
    readonly_fields = (
        'id',
        'source_type',
        'mobile_verified',
        'original_media_url',
        'branded_media_url',
        'branded_media_metadata',
        'branded_at',
        'branded_by',
        'created_at',
        'updated_at',
    )
    actions = ('approve_selected', 'reject_selected', 'flag_selected', 'block_uploaders', 'unblock_uploaders', 'increase_trust', 'decrease_trust')
    list_per_page = 50
    show_full_result_count = False
    list_select_related = ('user', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')

    @admin.action(description='Approve selected')
    def approve_selected(self, request, queryset):
        for submission in queryset:
            ModerationService.approve(submission, admin_user=request.user)

    @admin.action(description='Reject selected')
    def reject_selected(self, request, queryset):
        for submission in queryset:
            ModerationService.reject(submission, admin_user=request.user)

    @admin.action(description='Flag selected')
    def flag_selected(self, request, queryset):
        for submission in queryset:
            ModerationService.flag(submission, admin_user=request.user)

    @admin.action(description='Block uploader')
    def block_uploaders(self, request, queryset):
        for submission in queryset:
            ModerationService.block_uploader(submission, admin_user=request.user)

    @admin.action(description='Unblock uploader')
    def unblock_uploaders(self, request, queryset):
        for submission in queryset:
            ModerationService.unblock_uploader(submission, admin_user=request.user)

    @admin.action(description='Increase uploader trust')
    def increase_trust(self, request, queryset):
        for submission in queryset:
            ModerationService.increase_trust(submission, admin_user=request.user)

    @admin.action(description='Decrease uploader trust')
    def decrease_trust(self, request, queryset):
        for submission in queryset:
            ModerationService.decrease_trust(submission, admin_user=request.user)

    def report_count(self, obj):
        return obj.reports.count()

    def canonical_location_display(self, obj):
        location = obj.canonical_village or obj.canonical_subdistrict or obj.canonical_district or obj.canonical_state
        return getattr(location, 'name_en', '') or '-'

    def delete_model(self, request, obj):
        self._delete_engagement_rows(UserNewsSubmission.objects.filter(pk=obj.pk))
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        self._delete_engagement_rows(queryset)
        super().delete_queryset(request, queryset)

    @staticmethod
    def _delete_engagement_rows(queryset):
        submission_ids = list(queryset.values_list('pk', flat=True))
        if not submission_ids:
            return
        UGCReaction.objects.filter(submission_id__in=submission_ids).delete()
        UGCBookmark.objects.filter(submission_id__in=submission_ids).delete()


@admin.register(ModerationLog)
class ModerationLogAdmin(admin.ModelAdmin):
    list_display = ('submission', 'admin_user', 'action', 'old_status', 'new_status', 'created_at')
    list_filter = ('action', 'old_status', 'new_status', 'created_at')
    search_fields = ('submission__title', 'submission__mobile', 'admin_user__email')
    readonly_fields = ('id', 'submission', 'admin_user', 'action', 'old_status', 'new_status', 'notes', 'created_at')
    list_per_page = 50
    show_full_result_count = False
    list_select_related = ('submission', 'admin_user')


@admin.register(UGCUserProfile)
class UGCUserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'reporter_level', 'trust_score', 'is_blocked_uploader', 'daily_upload_count', 'last_upload_at')
    list_filter = ('reporter_level', 'is_blocked_uploader')
    search_fields = ('user__email',)
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_per_page = 50
    show_full_result_count = False
    list_select_related = ('user',)


@admin.register(SubmissionReport)
class SubmissionReportAdmin(admin.ModelAdmin):
    list_display = ('submission', 'reporter_user', 'reason', 'status', 'created_at')
    list_filter = ('status', 'reason', 'created_at')
    search_fields = ('submission__title', 'submission__mobile', 'reporter_user__email')
    readonly_fields = ('id', 'created_at')
    list_per_page = 50
    show_full_result_count = False
    list_select_related = ('submission', 'reporter_user')


@admin.register(UGCReaction)
class UGCReactionAdmin(admin.ModelAdmin):
    list_display = ('submission', 'actor_type', 'reaction_type', 'created_at')
    list_filter = ('reaction_type', 'created_at')
    search_fields = ('submission__title', 'user__email', 'guest_actor_hash')
    readonly_fields = ('id', 'submission', 'user', 'guest_actor_hash', 'reaction_type', 'created_at', 'updated_at')
    list_select_related = ('submission', 'user')
    list_per_page = 50
    show_full_result_count = False

    @admin.display(description='Actor')
    def actor_type(self, obj):
        return 'User' if obj.user_id else 'Guest'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(UGCBookmark)
class UGCBookmarkAdmin(admin.ModelAdmin):
    list_display = ('submission', 'user', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('submission__title', 'user__email')
    readonly_fields = ('id', 'submission', 'user', 'created_at', 'updated_at')
    list_select_related = ('submission', 'user')
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

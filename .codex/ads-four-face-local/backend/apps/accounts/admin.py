"""
Accounts admin â€” User management and device session monitoring.
"""
import csv
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.html import format_html
from django.utils import timezone
from django.http import HttpResponse
from django.db.models import Count, Q
from .models import AccountDeletionRequest, DeviceSession, User, UserFollowedLocation, UserRecentLocation


class DeviceSessionInline(admin.TabularInline):
    """
    Show active device sessions directly inside user detail page.
    Admin can see all devices a user is logged into at a glance.
    """
    model = DeviceSession
    extra = 0
    readonly_fields = [
        'id', 'device_name', 'device_type', 'ip_address',
        'last_used_at', 'is_active', 'created_at',
    ]
    fields = [
        'device_name', 'device_type', 'ip_address',
        'last_used_at', 'is_active',
    ]
    can_delete = False
    show_change_link = False
    ordering = ['-last_used_at']
    max_num = 10

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """
    Full user management panel.
    Supports: search, filter, export to CSV, bulk activate/deactivate.
    """

    # â”€â”€ List View â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    list_display = [
        'email', 'full_name', 'preferred_language', 'canonical_location_display',
        'is_active', 'is_contributor', 'is_admin',
        'session_count', 'created_at',
    ]
    list_filter = [
        'is_active', 'is_contributor', 'is_admin',
        'is_staff', 'preferred_language', 'theme',
        ('created_at', admin.DateFieldListFilter),
    ]
    search_fields = ['email', 'full_name', 'location_state', 'location_district', 'location_subdistrict', 'location_village']
    autocomplete_fields = ['canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village']
    ordering = ['-created_at']
    date_hierarchy = 'created_at'
    list_per_page = 50
    list_select_related = True
    show_full_result_count = False      # Avoids expensive COUNT on large tables

    # â”€â”€ Detail View â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    readonly_fields = [
        'id', 'created_at', 'updated_at', 'last_login',
        'session_count', 'profile_image_preview',
    ]
    fieldsets = (
        ('Identity', {
            'fields': (
                'id', 'email', 'full_name',
                'profile_image', 'profile_image_preview',
            ),
        }),
        ('Preferences', {
            'fields': ('preferred_language', 'theme', 'font_size'),
            'classes': ('collapse',),
        }),
        ('Location', {
            'fields': (
                'location_state', 'location_district', 'location_subdistrict', 'location_village',
                'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village',
                'location_source', 'location_updated_at',
            ),
            'classes': ('collapse',),
        }),
        ('Roles & Permissions', {
            'fields': (
                'is_active', 'is_staff', 'is_admin',
                'is_contributor', 'is_superuser',
            ),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at', 'last_login'),
            'classes': ('collapse',),
        }),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': (
                'email', 'full_name', 'password1', 'password2',
                'is_active', 'is_contributor', 'is_admin',
            ),
        }),
    )
    inlines = [DeviceSessionInline]
    actions = [
        'activate_users', 'deactivate_users',
        'make_contributor', 'remove_contributor',
        'export_as_csv',
    ]

    # â”€â”€ Computed Columns â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.display(description='Location')
    def canonical_location_display(self, obj):
        location = obj.canonical_village or obj.canonical_subdistrict or obj.canonical_district or obj.canonical_state
        return getattr(location, 'name_en', '') or obj.location_village or obj.location_subdistrict or obj.location_district or obj.location_state or '-'

    @admin.display(description='Active Sessions')
    def session_count(self, obj):
        count = getattr(obj, '_active_session_count', 0)
        if count > 0:
            return format_html(
                '<span style="color: green; font-weight: bold;">{}</span>', count
            )
        return format_html('<span style="color: gray;">0</span>')

    @admin.display(description='Profile Image')
    def profile_image_preview(self, obj):
        if obj.profile_image:
            return format_html(
                '<img src="{}" style="height:60px; border-radius:50%;" />',
                obj.profile_image.url,
            )
        return 'â€”'

    # â”€â”€ Bulk Actions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.action(description='Activate selected users')
    def activate_users(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} user(s) activated.')

    @admin.action(description='Deactivate selected users')
    def deactivate_users(self, request, queryset):
        updated = queryset.exclude(id=request.user.id).update(is_active=False)
        self.message_user(request, f'{updated} user(s) deactivated.')

    @admin.action(description='Grant Contributor role')
    def make_contributor(self, request, queryset):
        updated = queryset.update(is_contributor=True)
        self.message_user(request, f'{updated} user(s) granted Contributor role.')

    @admin.action(description='Remove Contributor role')
    def remove_contributor(self, request, queryset):
        updated = queryset.update(is_contributor=False)
        self.message_user(request, f'{updated} user(s) Contributor role removed.')

    @admin.action(description='Export selected users to CSV')
    def export_as_csv(self, request, queryset):
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="users_export.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'Email', 'Full Name', 'Language',
            'Is Active', 'Is Contributor', 'Is Admin', 'Created At',
        ])
        for user in queryset.values_list(
            'id', 'email', 'full_name', 'preferred_language',
            'is_active', 'is_contributor', 'is_admin', 'created_at',
        ):
            writer.writerow(user)
        return response

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
        ).annotate(
            _active_session_count=Count('device_sessions', filter=Q(device_sessions__is_active=True)),
        )


@admin.register(DeviceSession)
class DeviceSessionAdmin(admin.ModelAdmin):
    """
    Device session management.
    Admin can see all active sessions and revoke suspicious ones.
    """
    list_display = [
        'user_email', 'device_name', 'device_type',
        'ip_address', 'is_active', 'last_used_at', 'created_at',
    ]
    list_filter = ['device_type', 'is_active']
    search_fields = ['user__email', 'device_name', 'device_id', 'ip_address']
    readonly_fields = [
        'id', 'user', 'device_id', 'refresh_token_jti',
        'created_at', 'updated_at',
    ]
    ordering = ['-last_used_at']
    list_per_page = 50
    list_select_related = ['user']
    actions = ['revoke_sessions']

    @admin.display(description='User Email')
    def user_email(self, obj):
        return obj.user.email

    @admin.action(description='Revoke selected sessions')
    def revoke_sessions(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} session(s) revoked.')

    def has_add_permission(self, request):
        return False
    
    
    
# from django.contrib import admin
# from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
# from .models import User, DeviceSession


# @admin.register(User)
# class UserAdmin(BaseUserAdmin):
#     list_display = ['email', 'full_name', 'is_active', 'is_contributor', 'is_admin', 'created_at']
#     list_filter = ['is_active', 'is_contributor', 'is_admin', 'preferred_language']
#     search_fields = ['email', 'full_name']
#     ordering = ['-created_at']
#     readonly_fields = ['id', 'created_at', 'updated_at', 'last_login']

#     fieldsets = (
#         ('Identity',    {'fields': ('id', 'email', 'password', 'full_name', 'profile_image')}),
#         ('Preferences', {'fields': ('preferred_language', 'theme', 'font_size')}),
#         ('Roles',       {'fields': ('is_active', 'is_staff', 'is_admin', 'is_contributor', 'is_superuser')}),
#         ('Timestamps',  {'fields': ('created_at', 'updated_at', 'last_login')}),
#     )
#     add_fieldsets = (
#         (None, {
#             'classes': ('wide',),
#             'fields': ('email', 'full_name', 'password1', 'password2', 'is_active'),
#         }),
#     )


# @admin.register(DeviceSession)
# class DeviceSessionAdmin(admin.ModelAdmin):
#     list_display = ['user', 'device_name', 'device_type', 'is_active', 'last_used_at', 'ip_address']
#     list_filter = ['device_type', 'is_active']
#     search_fields = ['user__email', 'device_name', 'device_id']
#     readonly_fields = ['id', 'created_at', 'updated_at', 'refresh_token_jti']
#     ordering = ['-last_used_at']


@admin.register(UserFollowedLocation)
class UserFollowedLocationAdmin(admin.ModelAdmin):
    list_display = ['user', 'label', 'location_type', 'location_name', 'is_active', 'last_used_at', 'updated_at']
    list_filter = ['label', 'is_active']
    search_fields = ['user__email', 'state__name_en', 'district__name_en', 'subdistrict__name_en', 'village__name_en']
    autocomplete_fields = ['user', 'state', 'district', 'subdistrict', 'village']
    readonly_fields = ['id', 'created_at', 'updated_at']
    list_select_related = ['user', 'state', 'district', 'subdistrict', 'village']
    ordering = ['-updated_at']
    list_per_page = 50
    show_full_result_count = False


@admin.register(UserRecentLocation)
class UserRecentLocationAdmin(admin.ModelAdmin):
    list_display = ['user', 'location_type', 'location_name', 'used_at']
    list_filter = [('used_at', admin.DateFieldListFilter)]
    search_fields = ['user__email', 'state__name_en', 'district__name_en', 'subdistrict__name_en', 'village__name_en']
    autocomplete_fields = ['user', 'state', 'district', 'subdistrict', 'village']
    readonly_fields = ['id', 'created_at', 'updated_at']
    list_select_related = ['user', 'state', 'district', 'subdistrict', 'village']
    ordering = ['-used_at']
    list_per_page = 50
    show_full_result_count = False


@admin.register(AccountDeletionRequest)
class AccountDeletionRequestAdmin(admin.ModelAdmin):
    """Read-only mirror of the deletion queue. Approvals run through the admin API
    so the purge/anonymise pipeline and audit trail always execute."""
    list_display = ['user_email', 'user_identifier', 'status', 'reason', 'created_at', 'reviewed_at', 'executed_at']
    list_filter = ['status', 'reason', ('created_at', admin.DateFieldListFilter), ('executed_at', admin.DateFieldListFilter)]
    search_fields = ['user_email', 'user_full_name', 'user_identifier']
    readonly_fields = [
        'id', 'user', 'user_identifier', 'user_email', 'user_full_name', 'reason', 'notes',
        'status', 'requested_ip', 'reviewed_by', 'reviewed_at', 'admin_notes',
        'executed_at', 'purge_summary', 'created_at', 'updated_at',
    ]
    list_select_related = ['user', 'reviewed_by']
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

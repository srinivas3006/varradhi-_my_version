from django.contrib import admin

from .models import Feedback


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ['subject', 'type', 'status', 'user', 'created_at']
    list_filter = ['status', 'type', 'created_at']
    search_fields = ['subject', 'message', 'device_id', 'user__email']
    readonly_fields = ['id', 'user', 'device_id', 'type', 'subject', 'message', 'content_type',
                       'content_id', 'app_version', 'status', 'admin_notes', 'admin_reply',
                       'resolved_by', 'resolved_at', 'created_at', 'updated_at']

    def has_add_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_admin

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_admin

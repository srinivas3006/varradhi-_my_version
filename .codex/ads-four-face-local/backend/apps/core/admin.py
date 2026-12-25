"""
Core app admin — site-wide admin configuration.
Customizes the Django admin panel branding and layout.
"""
from django.contrib import admin
from django.utils.html import format_html
from django.urls import reverse
from django.utils.safestring import mark_safe

from .models import RetentionPolicy


# ── Admin Site Branding ───────────────────────────────────────────────────────
admin.site.site_header = format_html(
    '<span style="color:#1A237E; font-weight:bold;">VARADHI</span> '
    '<span style="color:#F57F17;">Admin Panel</span>'
)
admin.site.site_title = 'VARADHI Admin'
admin.site.index_title = 'Content Management System'


@admin.register(RetentionPolicy)
class RetentionPolicyAdmin(admin.ModelAdmin):
    list_display = ('policy_summary', 'active', 'cleanup_interval_minutes', 'dry_run_mode', 'batch_delete_size', 'updated_at')
    list_editable = ('active', 'cleanup_interval_minutes', 'dry_run_mode', 'batch_delete_size')
    readonly_fields = ('created_at', 'updated_at')
    @admin.display(description='Policy')
    def policy_summary(self, obj):
        return f'Live {obj.live_video_retention_hours}h / Shorts {obj.shorts_retention_days}d / Videos {obj.latest_video_retention_days}d'

    fieldsets = (
        ('Retention windows', {'fields': ('live_video_retention_hours', 'shorts_retention_days', 'latest_video_retention_days', 'trending_video_retention_days', 'article_retention_days')}),
        ('Scheduler & Safety', {'fields': ('cleanup_interval_minutes', 'batch_delete_size', 'dry_run_mode', 'enable_live_cleanup', 'enable_video_cleanup', 'enable_article_cleanup', 'enable_cache_cleanup', 'enable_db_optimization')}),
        ('Cache tuning', {'fields': ('feed_cache_ttl_seconds', 'shorts_cache_ttl_seconds', 'cache_invalidation_frequency_minutes')}),
        ('Timestamps', {'fields': ('created_at', 'updated_at')}),
    )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        # Inform admin that periodic task was upserted (best-effort)
        try:
            from django_celery_beat.models import PeriodicTask
            pt = PeriodicTask.objects.filter(name='retention-cleanup').first()
            if pt:
                self.message_user(request, f'PeriodicTask updated: {pt.name} (enabled={pt.enabled})')
        except Exception:
            pass

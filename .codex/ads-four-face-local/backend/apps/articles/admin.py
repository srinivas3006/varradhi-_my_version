"""
Articles admin Ã¢â‚¬â€ full content management for articles, blogs,
live news, and e-papers.
"""
import csv
from django.contrib import admin
from django.conf import settings
from django import forms
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.utils.html import format_html
from django.utils import timezone
from django.http import HttpResponse
from django.db.models import Count, Sum
from pathlib import Path
import uuid
from .models import Article, ArticleComment, ArticleCommentModerationLog, ArticleCommentReport, ArticleMedia, ArticleReaction, ArticleReport, ArticleWorkflowLog, Blog, LiveNews, EPaper, NewsVideo, TTSCache, TTSMetrics, ReadingHistory, RecommendationStats
from .services.comment_service import ArticleCommentService
from apps.locations.services.location_reference_service import LocationReferenceService


@admin.register(ArticleMedia)
class ArticleMediaAdmin(admin.ModelAdmin):
    list_display = ('article', 'media_type', 'sort_order', 'is_primary', 'created_at')
    list_filter = ('media_type', 'is_primary', 'created_at')
    search_fields = ('article__title', 'url', 'caption')
    readonly_fields = ('id', 'created_at', 'updated_at')
    list_select_related = ('article',)
    autocomplete_fields = ('article',)
    list_per_page = 50
    show_full_result_count = False


class ArticleStatusFilter(admin.SimpleListFilter):
    """Custom filter that shows counts per status."""
    title = 'Publication Status'
    parameter_name = 'status'

    def lookups(self, request, model_admin):
        return [
            ('draft',       'Draft'),
            ('in_review',   'In Review'),
            ('approved',    'Approved'),
            ('scheduled',   'Scheduled'),
            ('published',   'Published'),
            ('rejected',    'Rejected'),
            ('archived',    'Archived'),
        ]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(status=self.value())
        return queryset



class FreshnessFilter(admin.SimpleListFilter):
    title = 'Freshness'
    parameter_name = 'freshness'

    def lookups(self, request, model_admin):
        return [
            ('today', 'Today'),
            ('yesterday', 'Yesterday'),
            ('older', 'Older'),
        ]

    def queryset(self, request, queryset):
        from django.utils import timezone
        today = timezone.localdate()
        yesterday = today - timezone.timedelta(days=1)
        v = self.value()
        if v == 'today':
            return queryset.filter(published_at__date=today)
        if v == 'yesterday':
            return queryset.filter(published_at__date=yesterday)
        if v == 'older':
            return queryset.exclude(published_at__date__in=[today, yesterday])
        return queryset


class ArticleAdminForm(forms.ModelForm):
    thumbnail_upload = forms.ImageField(
        required=False,
        help_text='Upload an image to replace thumbnail_url.',
    )
    city = forms.CharField(required=False, help_text='City/town for local article targeting.')
    subdistrict = forms.CharField(required=False, help_text='Mandal/subdistrict for local article targeting.')
    village = forms.CharField(required=False, help_text='Village/locality for local article targeting.')

    class Meta:
        model = Article
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        metadata = getattr(self.instance, 'metadata', None) or {}
        for field_name in ('city', 'subdistrict', 'village'):
            self.fields[field_name].initial = metadata.get(field_name, '')

    def clean(self):
        cleaned_data = super().clean()
        try:
            LocationReferenceService.validate_values(
                state=cleaned_data.get('canonical_state'),
                district=cleaned_data.get('canonical_district'),
                subdistrict=cleaned_data.get('canonical_subdistrict'),
                village=cleaned_data.get('canonical_village'),
            )
        except ValidationError as exc:
            raise forms.ValidationError(exc)

        video_file = cleaned_data.get('video_file')
        video_url = str(cleaned_data.get('video_url') or '').strip()
        media_type = cleaned_data.get('media_type')
        duration = int(cleaned_data.get('video_duration_seconds') or 0)
        max_duration = int(getattr(settings, 'ARTICLE_VIDEO_MAX_DURATION_SECONDS', 120) or 120)
        if duration > max_duration:
            raise forms.ValidationError({
                'video_duration_seconds': f'Article videos must be {max_duration} seconds or shorter.'
            })
        if media_type == Article.MediaType.VIDEO and not video_file and not video_url:
            raise forms.ValidationError('Video articles require video_file or video_url.')
        if video_file and getattr(video_file, 'file', None):
            from apps.ugc.validators.media_validator import validate_uploaded_media

            validation = validate_uploaded_media(video_file, 'VIDEO')
            if not validation.valid:
                raise forms.ValidationError({'video_file': validation.errors})
        return cleaned_data



@admin.register(ArticleReaction)
class ArticleReactionAdmin(admin.ModelAdmin):
    list_display = ['article_title', 'actor_type', 'reaction_type', 'created_at', 'updated_at']
    list_filter = ['reaction_type', 'created_at', 'updated_at']
    search_fields = ['article__title', 'article__slug', 'user__email', 'guest_actor_hash']
    readonly_fields = ['id', 'article', 'user', 'guest_actor_hash', 'reaction_type', 'created_at', 'updated_at']
    list_select_related = ['article', 'user']
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False

    def article_title(self, obj):
        return obj.article.title[:80] if obj.article else '-'

    def actor_type(self, obj):
        return 'User' if obj.user_id else 'Guest'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ArticleReport)
class ArticleReportAdmin(admin.ModelAdmin):
    list_display = ['article', 'reporter', 'reason', 'status', 'created_at']
    list_filter = ['status', 'reason', 'created_at']
    search_fields = ['article__title', 'article__slug', 'reporter__email', 'notes']
    readonly_fields = ['id', 'article', 'reporter', 'reason', 'notes', 'created_at', 'updated_at']
    list_select_related = ['article', 'reporter', 'reviewed_by']
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False


@admin.register(ArticleComment)
class ArticleCommentAdmin(admin.ModelAdmin):
    list_display = ['content_preview', 'article_title', 'author_email', 'parent_id', 'status', 'report_count', 'created_at', 'edited_at']
    list_filter = ['status', 'created_at', 'edited_at', 'reviewed_at']
    search_fields = ['content', 'article__title', 'article__slug', 'author__email', 'author__full_name']
    readonly_fields = [
        'id', 'article', 'author', 'parent', 'content', 'status', 'moderation_reason',
        'reviewed_by', 'reviewed_at', 'edited_at', 'deleted_at', 'deleted_by',
        'delete_reason', 'created_at', 'updated_at',
    ]
    list_select_related = ['article', 'author', 'parent', 'reviewed_by', 'deleted_by']
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False
    actions = ['publish_selected', 'hold_selected', 'reject_selected', 'hide_selected', 'restore_selected', 'remove_selected']

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(report_total=Count('reports'))

    def content_preview(self, obj):
        return (obj.content or '')[:80]

    def article_title(self, obj):
        return obj.article.title[:80] if obj.article else '-'

    def author_email(self, obj):
        return obj.author.email if obj.author else '-'

    def report_count(self, obj):
        return getattr(obj, 'report_total', 0)

    @admin.action(description='Publish selected comments')
    def publish_selected(self, request, queryset):
        self._moderate_queryset(request, queryset, ArticleComment.Status.PUBLISHED, 'published from Django admin')

    @admin.action(description='Hold selected comments')
    def hold_selected(self, request, queryset):
        self._moderate_queryset(request, queryset, ArticleComment.Status.HELD, 'held from Django admin')

    @admin.action(description='Reject selected comments')
    def reject_selected(self, request, queryset):
        self._moderate_queryset(request, queryset, ArticleComment.Status.REJECTED, 'rejected from Django admin')

    @admin.action(description='Hide selected comments')
    def hide_selected(self, request, queryset):
        self._moderate_queryset(request, queryset, ArticleComment.Status.HIDDEN, 'hidden from Django admin')

    @admin.action(description='Restore selected comments')
    def restore_selected(self, request, queryset):
        self._moderate_queryset(request, queryset, ArticleComment.Status.PUBLISHED, 'restored from Django admin')

    @admin.action(description='Remove selected comments through comment lifecycle')
    def remove_selected(self, request, queryset):
        updated = 0
        for comment in queryset:
            try:
                ArticleCommentService.delete_comment(
                    comment_id=str(comment.id),
                    actor=request.user,
                    reason='deleted from Django admin',
                )
                updated += 1
            except Exception as exc:
                self.message_user(request, f'Comment {comment.id} skipped: {exc}', level='warning')
        self.message_user(request, f'{updated} comment(s) removed through lifecycle.')

    def _moderate_queryset(self, request, queryset, status_value, reason):
        updated = 0
        for comment in queryset:
            try:
                ArticleCommentService.moderate(
                    comment_id=str(comment.id),
                    new_status=status_value,
                    actor=request.user,
                    reason=reason,
                )
                updated += 1
            except Exception as exc:
                self.message_user(request, f'Comment {comment.id} skipped: {exc}', level='warning')
        self.message_user(request, f'{updated} comment(s) updated.')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return bool(getattr(request.user, 'is_superuser', False))


@admin.register(ArticleCommentModerationLog)
class ArticleCommentModerationLogAdmin(admin.ModelAdmin):
    list_display = ['comment', 'from_status', 'to_status', 'source', 'actor_email', 'created_at']
    list_filter = ['source', 'from_status', 'to_status', 'created_at']
    search_fields = ['comment__content', 'comment__article__title', 'actor__email']
    readonly_fields = ['id', 'comment', 'from_status', 'to_status', 'actor', 'source', 'reason', 'metadata', 'created_at']
    list_select_related = ['comment', 'comment__article', 'actor']
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False

    def actor_email(self, obj):
        return obj.actor.email if obj.actor else '-'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ArticleCommentReport)
class ArticleCommentReportAdmin(admin.ModelAdmin):
    list_display = ['comment_preview', 'reporter_email', 'reason', 'status', 'created_at', 'reviewed_at']
    list_filter = ['status', 'reason', 'created_at', 'reviewed_at']
    search_fields = ['comment__content', 'comment__article__title', 'reporter__email']
    readonly_fields = ['id', 'comment', 'reporter', 'reason', 'notes', 'created_at', 'updated_at']
    list_select_related = ['comment', 'comment__article', 'reporter', 'reviewed_by']
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False

    def comment_preview(self, obj):
        return (obj.comment.content or '')[:80] if obj.comment else '-'

    def reporter_email(self, obj):
        return obj.reporter.email if obj.reporter else '-'

    def has_add_permission(self, request):
        return False


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    form = ArticleAdminForm

    # Ã¢â€â‚¬Ã¢â€â‚¬ List View Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬
    list_display = [
        'title_truncated', 'category', 'author_name',
        'status_badge', 'language', 'is_featured', 'is_breaking',
        'freshness', 'view_count', 'comment_count', 'published_at',
    ]
    list_filter = [
        ArticleStatusFilter,
        FreshnessFilter,
        'is_featured', 'is_breaking', 'language',
        'category',
        ('published_at', admin.DateFieldListFilter),
        ('created_at', admin.DateFieldListFilter),
    ]
    search_fields = ['title', 'slug', 'source_name', 'author__email']
    ordering = ['-created_at']
    date_hierarchy = 'published_at'
    list_per_page = 50
    list_select_related = ['category', 'author']
    list_editable = ['is_featured', 'is_breaking']
    actions = [
        'publish_articles', 'archive_articles',
        'mark_as_featured', 'unmark_as_featured',
        'export_as_csv',
    ]

    # Ã¢â€â‚¬Ã¢â€â‚¬ Detail View Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬
    readonly_fields = [
        'id', 'slug', 'url_hash', 'view_count', 'comment_count',
        'read_time_minutes', 'created_at', 'updated_at',
        'thumbnail_preview', 'video_preview', 'search_vector',
    ]
    fieldsets = (
        ('Content', {
            'fields': (
                'id', 'title', 'slug', 'summary',
                'content', 'thumbnail_upload', 'thumbnail_url', 'thumbnail_preview',
                'media_type', 'video_file', 'video_url', 'video_duration_seconds', 'video_preview',
            ),
        }),
        ('Classification', {
            'fields': ('category', 'author', 'language'),
        }),
        ('External Source', {
            'fields': ('source_url', 'source_name', 'source_logo_url', 'url_hash'),
            'classes': ('collapse',),
        }),
        ('Status & Scheduling', {
            'fields': (
                'status', 'is_featured', 'is_breaking',
                'scheduled_at', 'published_at',
            ),
        }),
        ('Location', {
            'fields': (
                'coverage_level',
                'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village',
                'state', 'district', 'city', 'subdistrict', 'village',
                'is_regional', 'is_andhra', 'is_telangana',
                'priority_score', 'location_tags',
            ),
        }),
        ('SEO', {
            'fields': ('seo_title', 'seo_description', 'seo_tags'),
            'classes': ('collapse',),
        }),
        ('Metrics', {
            'fields': ('view_count', 'comment_count', 'read_time_minutes'),
            'classes': ('collapse',),
        }),
        ('Search', {
            'fields': ('search_vector',),
            'classes': ('collapse',),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    raw_id_fields = ['author', 'category']   # Prevents slow dropdown on large tables
    autocomplete_fields = ['canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village']

    # Ã¢â€â‚¬Ã¢â€â‚¬ Computed Columns Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬
    @admin.display(description='Title')
    def title_truncated(self, obj):
        return obj.title[:70] + '...' if len(obj.title) > 70 else obj.title

    @admin.display(description='Author')
    def author_name(self, obj):
        if obj.author:
            return obj.author.full_name or obj.author.email
        return format_html('<em style="color:gray;">{}</em>', obj.source_name or 'Ã¢â‚¬â€')

    @admin.display(description='Status')
    def status_badge(self, obj):
        colors = {
            'draft': '#888',
            'scheduled': '#f39c12',
            'published': '#27ae60',
            'archived': '#c0392b',
        }
        color = colors.get(obj.status, '#888')
        return format_html(
            '<span style="background:{}; color:white; padding:2px 8px; '
            'border-radius:10px; font-size:11px;">{}</span>',
            color, obj.status.upper(),
        )

    @admin.display(description='Freshness')
    def freshness(self, obj):
        from django.utils import timezone
        if not obj.published_at:
            return 'Ã¢â‚¬â€'
        pub = timezone.localtime(obj.published_at).date()
        today = timezone.localdate()
        if pub == today:
            return 'Today'
        if pub == today - timezone.timedelta(days=1):
            return 'Yesterday'
        return 'Older'

    @admin.display(description='Video')
    def video_preview(self, obj):
        url = obj.video_url
        if not url and obj.video_file:
            try:
                url = obj.video_file.url
            except Exception:
                url = ''
        if url:
            return format_html('<a href="{}" target="_blank">Open video</a>', url)
        return '-'

    @admin.display(description='Thumbnail')
    def thumbnail_preview(self, obj):
        if obj.thumbnail_url:
            return format_html(
                '<img src="{}" style="max-height:80px; border-radius:4px;" />',
                obj.thumbnail_url,
            )
        return 'Ã¢â‚¬â€'

    # Ã¢â€â‚¬Ã¢â€â‚¬ Bulk Actions Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬
    @admin.action(description='Publish selected articles')
    def publish_articles(self, request, queryset):
        from apps.articles.services.article_service import ArticleService
        updated = 0
        for article in queryset.filter(status__in=['draft', 'scheduled']).iterator(chunk_size=100):
            ArticleService.publish_article(article)
            updated += 1
        ArticleService.invalidate_feed_cache()
        self.message_user(request, f'{updated} article(s) published.')

    @admin.action(description='Archive selected articles')
    def archive_articles(self, request, queryset):
        updated = queryset.update(status='archived')
        from apps.articles.services.article_service import ArticleService
        ArticleService.invalidate_feed_cache()
        self.message_user(request, f'{updated} article(s) archived.')

    @admin.action(description='Mark as Featured')
    def mark_as_featured(self, request, queryset):
        updated = queryset.update(is_featured=True)
        self.message_user(request, f'{updated} article(s) marked as featured.')

    @admin.action(description='Remove Featured flag')
    def unmark_as_featured(self, request, queryset):
        updated = queryset.update(is_featured=False)
        self.message_user(request, f'{updated} article(s) unfeatured.')

    @admin.action(description='Export selected articles to CSV')
    def export_as_csv(self, request, queryset):
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="articles_export.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'Title', 'Category', 'Author',
            'Status', 'Language', 'Views', 'Published At',
        ])
        for article in queryset.select_related('category', 'author'):
            writer.writerow([
                str(article.id),
                article.title,
                article.category.name,
                article.author.email if article.author else article.source_name,
                article.status,
                article.language,
                article.view_count,
                article.published_at,
            ])
        return response

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')

    def save_model(self, request, obj, form, change):
        cleaned_data = getattr(form, 'cleaned_data', {}) if form else {}
        # Keep legacy or custom admin form submissions from violating the
        # non-null database contract while retaining Global as the safe reach.
        if not obj.coverage_level:
            obj.coverage_level = Article.CoverageLevel.GLOBAL
        uploaded = cleaned_data.get('thumbnail_upload')
        if obj.video_file or obj.video_url:
            obj.media_type = Article.MediaType.VIDEO
        elif obj.media_type == Article.MediaType.VIDEO:
            obj.media_type = Article.MediaType.IMAGE

        if uploaded:
            suffix = Path(uploaded.name).suffix.lower() or '.jpg'
            storage_path = f'articles/thumbnails/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{suffix}'
            saved_path = default_storage.save(storage_path, uploaded)
            if not default_storage.exists(saved_path):
                raise ValidationError('Thumbnail upload could not be verified in storage.')
            thumbnail_url = default_storage.url(saved_path)
            if thumbnail_url.startswith('/'):
                thumbnail_url = request.build_absolute_uri(thumbnail_url)
            obj.thumbnail_url = thumbnail_url
            obj.thumbnail_source = 'admin_upload'

        metadata = dict(obj.metadata or {})
        tags = list(obj.location_tags or [])
        for field_name in ('city', 'subdistrict', 'village'):
            value = str(cleaned_data.get(field_name) or '').strip()
            if value:
                metadata[field_name] = value
                if value not in tags:
                    tags.append(value)
            else:
                metadata.pop(field_name, None)
        for value in (obj.state, obj.district):
            value = str(value or '').strip()
            if value and value not in tags:
                tags.append(value)
        obj.metadata = metadata
        obj.location_tags = tags
        LocationReferenceService.sync_article(obj)

        if obj.status == Article.StatusChoice.PUBLISHED and not obj.published_at:
            obj.published_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(Blog)
class BlogAdmin(admin.ModelAdmin):

    list_display = [
        'title', 'author_name', 'category',
        'is_published', 'word_count_display', 'view_count',
        'published_at', 'created_at',
    ]
    list_filter = [
        'is_published',
        'category',
        ('published_at', admin.DateFieldListFilter),
    ]
    search_fields = ['title', 'slug', 'author__email']
    ordering = ['-created_at']
    list_per_page = 50
    list_select_related = ['author', 'category']
    list_editable = ['is_published']
    raw_id_fields = ['author', 'category']
    show_full_result_count = False
    readonly_fields = [
        'id', 'slug', 'view_count',
        'word_count_display', 'created_at', 'updated_at',
    ]
    fieldsets = (
        ('Content', {
            'fields': ('id', 'title', 'slug', 'content', 'thumbnail_url'),
        }),
        ('Classification', {
            'fields': ('author', 'category'),
        }),
        ('SEO', {
            'fields': ('seo_title', 'seo_description', 'seo_tags'),
            'classes': ('collapse',),
        }),
        ('Publishing', {
            'fields': ('is_published', 'scheduled_at', 'published_at'),
        }),
        ('Metrics', {
            'fields': ('view_count', 'word_count_display'),
            'classes': ('collapse',),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    actions = ['publish_blogs', 'unpublish_blogs']

    @admin.display(description='Author')
    def author_name(self, obj):
        return obj.author.display_name if obj.author else 'Ã¢â‚¬â€'

    @admin.display(description='Words')
    def word_count_display(self, obj):
        count = len(obj.content.split()) if obj.content else 0
        color = 'green' if count <= 60 else 'red'
        return format_html(
            '<span style="color:{};">{}/60</span>', color, count
        )

    @admin.action(description='Publish selected blogs')
    def publish_blogs(self, request, queryset):
        updated = queryset.update(is_published=True, published_at=timezone.now())
        self.message_user(request, f'{updated} blog(s) published.')

    @admin.action(description='Unpublish selected blogs')
    def unpublish_blogs(self, request, queryset):
        updated = queryset.update(is_published=False)
        self.message_user(request, f'{updated} blog(s) unpublished.')

    def save_model(self, request, obj, form, change):
        if not obj.slug:
            from django.utils.text import slugify
            obj.slug = slugify(obj.title)
        super().save_model(request, obj, form, change)


@admin.register(LiveNews)
class LiveNewsAdmin(admin.ModelAdmin):

    list_display = [
        'title', 'channel_name', 'youtube_video_id',
        'language', 'is_active', 'autoplay', 'sort_order', 'created_at',
    ]
    list_filter = ['is_active', 'autoplay', 'language']
    search_fields = ['title', 'channel_name', 'youtube_url']
    ordering = ['sort_order', '-created_at']
    list_editable = ['is_active', 'autoplay', 'sort_order']
    readonly_fields = ['id', 'youtube_video_id', 'created_at', 'updated_at']
    fieldsets = (
        ('Stream Info', {
            'fields': (
                'id', 'title', 'youtube_url', 'youtube_video_id',
                'thumbnail_url', 'description', 'channel_name', 'language',
            ),
        }),
        ('Display Settings', {
            'fields': ('is_active', 'autoplay', 'sort_order'),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )


@admin.register(EPaper)
class EPaperAdmin(admin.ModelAdmin):

    list_display = [
        'title', 'publisher_name', 'edition_date',
        'language', 'page_count', 'is_active', 'created_at',
    ]
    list_filter = ['is_active', 'language', 'publisher_name']
    search_fields = ['title', 'publisher_name']
    ordering = ['-edition_date']
    list_editable = ['is_active']
    date_hierarchy = 'edition_date'
    readonly_fields = ['id', 'created_at', 'updated_at', 'pdf_url_display']
    fieldsets = (
        ('Edition', {
            'fields': (
                'id', 'title', 'edition_date',
                'publisher_name', 'language', 'page_count',
            ),
        }),
        ('Files', {
            'fields': ('pdf_file', 'pdf_url_display', 'thumbnail_url'),
        }),
        ('Status', {
            'fields': ('is_active',),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='PDF URL (S3)')
    def pdf_url_display(self, obj):
        if obj.pdf_file:
            try:
                url = obj.pdf_file.url
                return format_html('<a href="{}" target="_blank">Open PDF Ã¢â€ â€”</a>', url)
            except Exception:
                return 'Ã¢â‚¬â€'
        return 'Ã¢â‚¬â€'


@admin.register(NewsVideo)
class NewsVideoAdmin(admin.ModelAdmin):
    list_display = (
        'title_truncated', 'channel_name', 'youtube_video_link',
        'is_short', 'duration_seconds', 'is_live', 'is_trending',
        'coverage_level', 'state', 'district', 'city', 'video_priority', 'published_at',
    )
    search_fields = ('title', 'channel_name', 'youtube_video_id')
    list_filter = ('is_short', 'is_live', 'is_trending', 'coverage_level', 'language')
    readonly_fields = ('id', 'youtube_video_id', 'created_at', 'updated_at', 'thumbnail_preview')
    list_select_related = []
    list_per_page = 50
    show_full_result_count = False
    actions = ['mark_as_short', 'unmark_as_short', 'export_videos_as_csv']

    @admin.display(description='Title')
    def title_truncated(self, obj):
        return obj.title[:75] + '...' if obj.title and len(obj.title) > 75 else (obj.title or 'Ã¢â‚¬â€')

    @admin.display(description='YouTube')
    def youtube_video_link(self, obj):
        if obj.youtube_video_id:
            url = f'https://www.youtube.com/watch?v={obj.youtube_video_id}'
            return format_html('<a href="{}" target="_blank">{}</a>', url, obj.youtube_video_id)
        return 'Ã¢â‚¬â€'

    @admin.display(description='Thumbnail')
    def thumbnail_preview(self, obj):
        if getattr(obj, 'thumbnail_url', None):
            return format_html(
                '<img src="{}" style="max-height:80px; border-radius:4px;" />',
                obj.thumbnail_url,
            )
        return 'Ã¢â‚¬â€'

    @admin.action(description='Mark selected videos as Shorts')
    def mark_as_short(self, request, queryset):
        updated = queryset.update(is_short=True)
        from apps.articles import video_feed_cache
        video_feed_cache.invalidate_shorts_feed()
        self.message_user(request, f'{updated} video(s) marked as Shorts.')

    @admin.action(description='Unmark selected videos as Shorts')
    def unmark_as_short(self, request, queryset):
        updated = queryset.update(is_short=False)
        from apps.articles import video_feed_cache
        video_feed_cache.invalidate_shorts_feed()
        self.message_user(request, f'{updated} video(s) unmarked as Shorts.')

    @admin.action(description='Export selected videos to CSV')
    def export_videos_as_csv(self, request, queryset):
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="news_videos_export.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'YouTube ID', 'Title', 'Channel', 'Is Short', 'Duration (s)', 'Views', 'Published At',
        ])
        for v in queryset:
            writer.writerow([
                str(v.id), v.youtube_video_id, v.title, v.channel_name,
                str(bool(v.is_short)), v.duration_seconds or 0, v.views_count or 0,
                v.published_at,
            ])
        return response


@admin.register(ArticleWorkflowLog)
class ArticleWorkflowLogAdmin(admin.ModelAdmin):
    list_display = ('article', 'actor', 'action', 'old_status', 'new_status', 'created_at')
    list_filter = ('action', 'old_status', 'new_status', 'created_at')
    search_fields = ('article__title', 'article__slug', 'actor__email')
    readonly_fields = ('id', 'article', 'actor', 'action', 'old_status', 'new_status', 'notes', 'created_at')
    raw_id_fields = ('article', 'actor')
    list_select_related = ('article', 'actor')
    list_per_page = 50
    show_full_result_count = False


@admin.register(TTSCache)
class TTSCacheAdmin(admin.ModelAdmin):
    list_display = ('content_hash', 'content_type', 'status', 'created_at')
    search_fields = ('content_hash',)
    list_filter = ('status', 'content_type')
    readonly_fields = ('id', 'created_at')


@admin.register(TTSMetrics)
class TTSMetricsAdmin(admin.ModelAdmin):
    list_display = ('date', 'generated', 'cache_hits', 'cache_misses', 'failures')
    readonly_fields = ('date',)


@admin.register(ReadingHistory)
class ReadingHistoryAdmin(admin.ModelAdmin):
    list_display = ('user', 'article', 'created_at')
    search_fields = ('user__email', 'article__slug')
    readonly_fields = ('id', 'created_at')
    raw_id_fields = ('user', 'article')
    list_select_related = ('user', 'article')
    list_per_page = 50
    show_full_result_count = False


@admin.register(RecommendationStats)
class RecommendationStatsAdmin(admin.ModelAdmin):
    list_display = ('date', 'article', 'impressions', 'clicks', 'dwell_seconds')
    search_fields = ('article__slug',)
    readonly_fields = ('date',)
    raw_id_fields = ('article',)
    list_select_related = ('article',)
    list_per_page = 50
    show_full_result_count = False

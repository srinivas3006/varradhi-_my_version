"""
Analytics admin — content performance and user preference insights.
"""
from django.contrib import admin
from django.utils.html import format_html
from .models import AnalyticsAggregate, AnalyticsEvent, DailyArticleStats, UserInterestProfile, UserPreference


@admin.register(DailyArticleStats)
class DailyArticleStatsAdmin(admin.ModelAdmin):

    list_display = [
        'article_title', 'date', 'views',
        'bookmarks_added', 'poll_votes', 'shares',
    ]
    list_filter = [
        ('date', admin.DateFieldListFilter),
        'article__category',
        'article__language',
    ]
    search_fields = ['article__title', 'article__slug']
    ordering = ['-date', '-views']
    readonly_fields = [
        'id', 'article', 'date', 'views',
        'bookmarks_added', 'poll_votes', 'shares',
        'created_at', 'updated_at',
    ]
    date_hierarchy = 'date'
    list_per_page = 100
    list_select_related = ['article', 'article__category']
    raw_id_fields = ['article']
    show_full_result_count = False

    @admin.display(description='Article')
    def article_title(self, obj):
        return obj.article.title[:70]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Protect analytics data — no accidental deletion
        return request.user.is_superuser

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'article', 'article__category',
        )


@admin.register(UserPreference)
class UserPreferenceAdmin(admin.ModelAdmin):

    list_display = [
        'user_email', 'top_categories_display',
        'categories_count', 'updated_at',
    ]
    search_fields = ['user__email', 'user__full_name']
    ordering = ['-updated_at']
    readonly_fields = [
        'id', 'user', 'category_weights',
        'top_categories', 'created_at', 'updated_at',
    ]
    list_per_page = 50
    list_select_related = ['user']
    raw_id_fields = ['user']
    show_full_result_count = False
    fieldsets = (
        ('User', {
            'fields': ('id', 'user'),
        }),
        ('Preference Data', {
            'fields': ('category_weights', 'top_categories'),
            'description': (
                'category_weights: {"sports": 0.9, "technology": 0.7}<br>'
                'top_categories: Ordered list of most-preferred categories.'
            ),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
        }),
    )
    actions = ['reset_preferences']

    @admin.display(description='User')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='Top Categories')
    def top_categories_display(self, obj):
        top = obj.top_categories[:5]
        if not top:
            return format_html('<em style="color:gray;">None yet</em>')
        badges = ''.join([
            f'<span style="background:#1A237E;color:white;padding:1px 6px;'
            f'border-radius:8px;font-size:11px;margin:1px;">{cat}</span>'
            for cat in top
        ])
        return format_html(badges)

    @admin.display(description='# Categories')
    def categories_count(self, obj):
        return len(obj.category_weights)

    @admin.action(description='Reset selected users\' preferences')
    def reset_preferences(self, request, queryset):
        updated = queryset.update(category_weights={}, top_categories=[])
        self.message_user(request, f'Preferences reset for {updated} user(s).')

    def has_add_permission(self, request):
        return False

@admin.register(AnalyticsEvent)
class AnalyticsEventAdmin(admin.ModelAdmin):
    list_display = ['event_type', 'content_title', 'location_display', 'category', 'language', 'device_type', 'occurred_at']
    list_filter = ['event_type', 'language', 'device_type', 'occurred_at']
    search_fields = ['article__title', 'article__slug', 'submission__title', 'notification__title', 'guest_hash', 'session_id']
    ordering = ['-occurred_at']
    list_select_related = ['article', 'submission', 'notification', 'category', 'state', 'district', 'subdistrict', 'village', 'user']
    readonly_fields = [field.name for field in AnalyticsEvent._meta.fields]
    list_per_page = 100
    raw_id_fields = ['article', 'submission', 'notification', 'category', 'state', 'district', 'subdistrict', 'village', 'user']
    show_full_result_count = False

    @admin.display(description='Content')
    def content_title(self, obj):
        content = obj.article or obj.submission
        return content.title[:70] if content else '-'

    @admin.display(description='Location')
    def location_display(self, obj):
        location = obj.village or obj.subdistrict or obj.district or obj.state
        return getattr(location, 'name_en', '-')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AnalyticsAggregate)
class AnalyticsAggregateAdmin(admin.ModelAdmin):
    list_display = ['period_type', 'period_start', 'event_type', 'location_display', 'category', 'language', 'event_count']
    list_filter = ['period_type', 'event_type', 'language', 'period_start']
    search_fields = ['category__name', 'state__name_en', 'district__name_en', 'subdistrict__name_en', 'village__name_en']
    ordering = ['-period_start', '-event_count']
    list_select_related = ['category', 'state', 'district', 'subdistrict', 'village']
    readonly_fields = [field.name for field in AnalyticsAggregate._meta.fields]
    list_per_page = 100
    raw_id_fields = ['category', 'state', 'district', 'subdistrict', 'village']
    show_full_result_count = False

    @admin.display(description='Location')
    def location_display(self, obj):
        location = obj.village or obj.subdistrict or obj.district or obj.state
        return getattr(location, 'name_en', '-')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(UserInterestProfile)
class UserInterestProfileAdmin(admin.ModelAdmin):
    list_display = ['user_email', 'guest_hash_short', 'total_events', 'last_event_at', 'updated_at']
    search_fields = ['user__email', 'user__full_name', 'guest_hash']
    ordering = ['-last_event_at', '-updated_at']
    list_select_related = ['user']
    readonly_fields = [field.name for field in UserInterestProfile._meta.fields]
    list_per_page = 100
    raw_id_fields = ['user']
    show_full_result_count = False

    @admin.display(description='User')
    def user_email(self, obj):
        return obj.user.email if obj.user else '-'

    @admin.display(description='Guest Hash')
    def guest_hash_short(self, obj):
        return f'{obj.guest_hash[:12]}...' if obj.guest_hash else '-'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

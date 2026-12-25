"""
Bookmarks admin — read-only insight into user saves.
"""
from django.contrib import admin
from django.utils.html import format_html
from django.db.models import Count
from .models import Bookmark


@admin.register(Bookmark)
class BookmarkAdmin(admin.ModelAdmin):

    list_display = [
        'user_email', 'article_title',
        'article_category', 'created_at',
    ]
    list_filter = [
        ('created_at', admin.DateFieldListFilter),
        'article__category',
    ]
    search_fields = [
        'user__email', 'user__full_name',
        'article__title', 'article__slug',
    ]
    ordering = ['-created_at']
    readonly_fields = ['id', 'user', 'article', 'created_at', 'updated_at']
    list_per_page = 50
    list_select_related = ['user', 'article', 'article__category']
    raw_id_fields = ['user', 'article']
    show_full_result_count = False
    date_hierarchy = 'created_at'

    @admin.display(description='User')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='Article')
    def article_title(self, obj):
        return obj.article.title[:70]

    @admin.display(description='Category')
    def article_category(self, obj):
        return obj.article.category.name

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'user', 'article', 'article__category',
        )

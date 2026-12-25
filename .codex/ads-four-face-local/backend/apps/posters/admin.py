from django.contrib import admin
from django.utils.html import format_html

from apps.posters.models import Poster, PosterCategory, PosterImage


@admin.register(PosterCategory)
class PosterCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'icon', 'sort_order', 'is_active', 'updated_at']
    list_filter = ['is_active']
    search_fields = ['name', 'slug']
    ordering = ['sort_order', 'name']


class PosterImageInline(admin.TabularInline):
    model = PosterImage
    extra = 0
    fields = ['image', 'image_url', 'caption', 'sort_order', 'is_active']


@admin.register(Poster)
class PosterAdmin(admin.ModelAdmin):
    list_display = ['title', 'category', 'language', 'is_active', 'starts_at', 'ends_at', 'sort_order', 'event_date', 'created_at']
    list_filter = ['category', 'language', 'is_active', 'event_date', 'starts_at', 'ends_at']
    search_fields = ['title', 'festival_name']
    ordering = ['sort_order', '-created_at']
    readonly_fields = ['image_preview', 'created_at', 'updated_at']
    show_full_result_count = False
    fields = [
        'title',
        'category',
        'image',
        'image_preview',
        'image_url',
        'thumbnail_url',
        'language',
        'festival_name',
        'event_date',
        'starts_at',
        'ends_at',
        'is_active',
        'sort_order',
        'created_at',
        'updated_at',
    ]
    inlines = [PosterImageInline]

    @admin.display(description='Preview')
    def image_preview(self, obj):
        url = ''
        if getattr(obj, 'image', None):
            try:
                url = obj.image.url
            except ValueError:
                url = ''
        url = url or obj.image_url
        if not url:
            return '-'
        return format_html('<img src="{}" style="max-height:120px; border-radius:4px;" />', url)


@admin.register(PosterImage)
class PosterImageAdmin(admin.ModelAdmin):
    list_display = ['poster', 'sort_order', 'is_active', 'caption', 'created_at']
    list_filter = ['is_active', 'created_at']
    search_fields = ['poster__title', 'caption']
    ordering = ['poster', 'sort_order', 'created_at']
    autocomplete_fields = ['poster']
    list_select_related = ['poster']
    list_per_page = 50
    show_full_result_count = False

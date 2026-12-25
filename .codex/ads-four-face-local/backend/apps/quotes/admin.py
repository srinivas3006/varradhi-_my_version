from django.contrib import admin

from .models import Quote


@admin.register(Quote)
class QuoteAdmin(admin.ModelAdmin):
    list_display = ['text_preview', 'author', 'is_active', 'created_at']
    list_filter = ['is_active']
    search_fields = ['text', 'author']

    def text_preview(self, obj):
        return obj.text[:80]

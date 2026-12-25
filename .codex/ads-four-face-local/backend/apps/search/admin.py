"""
Search admin — keyword analytics and GDPR management.
"""
from django.contrib import admin
from django.utils.html import format_html
from django.db.models import Count
from .models import SearchLog


class ZeroResultFilter(admin.SimpleListFilter):
    title = 'Result Count'
    parameter_name = 'has_results'

    def lookups(self, request, model_admin):
        return [
            ('yes', 'Has Results'),
            ('no', 'Zero Results'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(result_count__gt=0)
        if self.value() == 'no':
            return queryset.filter(result_count=0)
        return queryset


@admin.register(SearchLog)
class SearchLogAdmin(admin.ModelAdmin):

    list_display = [
        'keyword', 'result_count_display', 'language',
        'user_email', 'is_anonymized', 'created_at',
    ]
    list_filter = [
        ZeroResultFilter,
        'language', 'is_anonymized',
        ('created_at', admin.DateFieldListFilter),
    ]
    search_fields = ['keyword', 'user__email']
    ordering = ['-created_at']
    readonly_fields = [
        'id', 'keyword', 'result_count', 'language',
        'user', 'is_anonymized', 'created_at', 'updated_at',
    ]
    date_hierarchy = 'created_at'
    list_per_page = 100
    list_select_related = ['user']
    raw_id_fields = ['user']
    show_full_result_count = False
    actions = ['anonymize_selected', 'export_trending_csv']

    @admin.display(description='Results')
    def result_count_display(self, obj):
        if obj.result_count == 0:
            return format_html(
                '<span style="color:red; font-weight:bold;">0</span>'
            )
        return format_html(
            '<span style="color:green;">{}</span>', obj.result_count
        )

    @admin.display(description='User')
    def user_email(self, obj):
        if obj.is_anonymized:
            return format_html('<em style="color:gray;">Anonymized</em>')
        return obj.user.email if obj.user else format_html(
            '<em style="color:gray;">Guest</em>'
        )

    @admin.action(description='Anonymize selected search logs (GDPR)')
    def anonymize_selected(self, request, queryset):
        updated = queryset.update(user=None, is_anonymized=True)
        self.message_user(request, f'{updated} search log(s) anonymized.')

    @admin.action(description='Export trending keywords to CSV')
    def export_trending_csv(self, request, queryset):
        import csv
        from django.http import HttpResponse
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="trending_searches.csv"'
        writer = csv.writer(response)
        writer.writerow(['Keyword', 'Search Count', 'Language'])

        trending = (
            queryset.filter(result_count__gt=0)
            .values('keyword', 'language')
            .annotate(count=Count('id'))
            .order_by('-count')[:100]
        )
        for row in trending:
            writer.writerow([row['keyword'], row['count'], row['language']])
        return response

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

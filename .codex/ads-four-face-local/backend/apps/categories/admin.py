"""
Categories admin — full content taxonomy management.
"""
from django import forms
from django.contrib import admin
from django.utils.html import format_html
from django.utils.text import slugify
from .cache import invalidate_category_cache
from .models import Category


class CategoryAdminForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = '__all__'

    def clean_name(self):
        name = (self.cleaned_data.get('name') or '').strip()
        queryset = Category.all_objects.all()
        if self.instance and self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if name and queryset.filter(name=name).exists():
            raise forms.ValidationError('A category with this name already exists.')
        return name

    def clean_slug(self):
        slug = (self.cleaned_data.get('slug') or '').strip()
        if not slug:
            name = (self.cleaned_data.get('name') or '').strip()
            slug = slugify(name)
        queryset = Category.all_objects.all()
        if self.instance and self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if slug and queryset.filter(slug=slug).exists():
            raise forms.ValidationError('A category with this slug already exists.')
        return slug


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    form = CategoryAdminForm

    # ── List View ─────────────────────────────────────────────────────────────
    list_display = [
        'name', 'slug', 'sort_order', 'article_count',
        'is_active', 'color_preview', 'created_at',
    ]
    list_filter = ['is_active']
    search_fields = ['name', 'slug']
    ordering = ['sort_order', 'name']
    list_editable = ['sort_order', 'is_active']   # Inline edit from list view
    list_per_page = 50

    # ── Detail View ───────────────────────────────────────────────────────────
    readonly_fields = [
        'id', 'created_at', 'updated_at',
        'article_count', 'color_preview',
    ]
    fieldsets = (
        ('Identity', {
            'fields': ('id', 'name', 'slug', 'description'),
        }),
        ('Display', {
            'fields': ('icon_url', 'color_hex', 'color_preview', 'sort_order'),
        }),
        ('Translations (JSONB)', {
            'fields': ('name_translations',),
            'description': (
                'Add translations as JSON: {"hi": "खेल", "te": "క్రీడలు", "ar": "رياضة"}'
            ),
        }),
        ('Status', {
            'fields': ('is_active',),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    prepopulated_fields = {'slug': ('name',)}
    actions = ['activate_categories', 'deactivate_categories']

    # ── Computed Columns ──────────────────────────────────────────────────────
    @admin.display(description='Articles')
    def article_count(self, obj):
        count = obj.articles.filter(
            status='published',
            deleted_at__isnull=True,
        ).count()
        return format_html('<strong>{}</strong>', count)

    @admin.display(description='Color')
    def color_preview(self, obj):
        return format_html(
            '<div style="width:30px; height:20px; background:{}; '
            'border:1px solid #ccc; border-radius:3px;"></div>',
            obj.color_hex,
        )

    # ── Bulk Actions ──────────────────────────────────────────────────────────
    @admin.action(description='Activate selected categories')
    def activate_categories(self, request, queryset):
        queryset.update(is_active=True)
        invalidate_category_cache()
        self.message_user(request, 'Selected categories activated and cache cleared.')

    @admin.action(description='Deactivate selected categories')
    def deactivate_categories(self, request, queryset):
        queryset.update(is_active=False)
        invalidate_category_cache()
        self.message_user(request, 'Selected categories deactivated and cache cleared.')

    def save_model(self, request, obj, form, change):
        """Auto-generate slug from name if not set."""
        if not obj.slug:
            obj.slug = slugify(obj.name)
        super().save_model(request, obj, form, change)
        # Invalidate cache after any save
        invalidate_category_cache()

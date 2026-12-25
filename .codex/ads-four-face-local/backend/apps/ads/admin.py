"""
Ads admin â€” banner management with CTR and performance metrics.
"""
from django import forms
from django.contrib import admin
from django.db import transaction
from django.utils.html import format_html
from apps.ugc.validators.media_validator import validate_uploaded_media
from .models import AdBanner, AdvertisementArea, AdvertisementBooking, AdvertisementPricing
from .services import AdService


class AdBannerAdminForm(forms.ModelForm):
    presentation_mode = forms.ChoiceField(choices=AdBanner.PresentationMode.choices, required=False)

    def clean_presentation_mode(self):
        return self.cleaned_data.get('presentation_mode') or self.instance.presentation_mode or 'single_image'

    class Meta:
        model = AdBanner
        fields = '__all__'

    def clean_video_file(self):
        video_file = self.cleaned_data.get('video_file')
        if video_file and 'video_file' in self.changed_data:
            validation = validate_uploaded_media(video_file, 'VIDEO')
            if not validation.valid:
                raise forms.ValidationError(validation.errors)
        return video_file

    def clean(self):
        cleaned = super().clean()
        ad_type = cleaned.get('ad_type')
        image = cleaned.get('image')
        image_url = cleaned.get('image_url')
        video_file = cleaned.get('video_file')
        video_url = cleaned.get('video_url')
        if ad_type == AdBanner.AdType.VIDEO and not (video_file or video_url):
            raise forms.ValidationError({'video_url': 'Provide either a video upload or video URL for video ads.'})
        if ad_type != AdBanner.AdType.VIDEO and not (image or image_url):
            raise forms.ValidationError({'image_url': 'Provide either an image upload or image URL for non-video ads.'})
        return cleaned


@admin.register(AdBanner)
class AdBannerAdmin(admin.ModelAdmin):
    form = AdBannerAdminForm

    list_display = [
        'title', 'ad_type', 'placement_zone', 'target_scope', 'area',
        'display_frequency', 'display_duration_seconds', 'daily_max_impressions_per_user', 'impression_count',
        'click_count', 'ctr_display', 'is_active',
        'is_running_display', 'start_date', 'end_date',
    ]
    list_filter = [
        'ad_type', 'placement_zone', 'target_scope', 'area', 'is_active',
        ('start_date', admin.DateFieldListFilter),
        ('end_date', admin.DateFieldListFilter),
    ]
    search_fields = ['title']
    ordering = ['-created_at']
    list_editable = ['is_active', 'display_frequency', 'display_duration_seconds', 'daily_max_impressions_per_user']
    list_per_page = 30
    autocomplete_fields = ['area']
    list_select_related = ['area']
    show_full_result_count = False
    readonly_fields = [
        'id', 'presentation_mode', 'impression_count', 'click_count',
        'viewable_impression_count', 'verified_impression_count', 'legacy_impression_count', 'metrics_reset_at',
        'ctr_display', 'media_preview',
        'created_at', 'updated_at',
    ]
    fieldsets = (
        ('Ad Identity', {
            'fields': ('id', 'title', 'ad_type', 'presentation_mode', 'placement_zone', 'target_scope', 'area'),
        }),
        ('Creative', {
            'fields': ('image', 'image_url', 'video_file', 'video_url', 'media_preview', 'destination_url'),
        }),
        ('Settings', {
            'fields': ('display_frequency', 'display_duration_seconds', 'daily_max_impressions_per_user', 'is_active'),
        }),
        ('Campaign Dates', {
            'fields': ('start_date', 'end_date'),
        }),
        ('Performance Metrics (Read-only)', {
            'fields': ('impression_count', 'click_count', 'ctr_display', 'viewable_impression_count',
                       'verified_impression_count', 'legacy_impression_count', 'metrics_reset_at'),
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',),
        }),
    )
    actions = [
        'activate_ads', 'deactivate_ads',
        'reset_metrics', 'sync_metrics_from_redis',
    ]

    # â”€â”€ Computed Columns â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.display(description='CTR')
    def ctr_display(self, obj):
        ctr = obj.ctr
        if ctr == 0:
            return format_html('<span style="color:gray;">0%</span>')
        color = 'green' if ctr >= 2 else 'orange' if ctr >= 0.5 else 'red'
        return format_html(
            '<span style="color:{}; font-weight:bold;">{}%</span>',
            color, ctr,
        )

    @admin.display(description='Running?')
    def is_running_display(self, obj):
        if obj.is_running:
            return format_html('<span style="color:green;">âœ“ Live</span>')
        return format_html('<span style="color:red;">âœ— Paused</span>')

    @admin.display(description='Preview')
    def media_preview(self, obj):
        image_url = obj.resolved_image_url
        video_url = obj.resolved_video_url
        if obj.ad_type == AdBanner.AdType.VIDEO and video_url:
            return format_html(
                '<video src="{}" poster="{}" style="max-height:120px; max-width:220px; border-radius:4px;" controls muted></video>',
                video_url,
                image_url,
            )
        if image_url:
            return format_html(
                '<img src="{}" style="max-height:80px; border-radius:4px;" />',
                image_url,
            )
        return '-'

    # â”€â”€ Bulk Actions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    @admin.action(description='Activate selected ads')
    def activate_ads(self, request, queryset):
        updated = queryset.filter(presentation_mode='single_image').update(is_active=True)
        with transaction.atomic():
            for ad in queryset.filter(presentation_mode='four_faces').select_for_update():
                if ad.ad_type == 'three_d' and ad.faces.count() == 4 and not ad.variants.exists():
                    ad.is_active = True
                    ad.save(update_fields=['is_active', 'updated_at'])
                    updated += 1
        AdService.invalidate_ad_cache()
        self.message_user(request, f'{updated} ad(s) activated.')

    @admin.action(description='Deactivate selected ads')
    def deactivate_ads(self, request, queryset):
        updated = queryset.update(is_active=False)
        AdService.invalidate_ad_cache()
        self.message_user(request, f'{updated} ad(s) deactivated.')

    @admin.action(description='âš ï¸ Reset impression and click metrics')
    def reset_metrics(self, request, queryset):
        updated = 0
        for pk in queryset.values_list('pk', flat=True):
            AdService.reset_metrics(str(pk))
            updated += 1
        self.message_user(request, f'Metrics reset for {updated} ad(s).')

    @admin.action(description='Sync metrics from Redis to DB now')
    def sync_metrics_from_redis(self, request, queryset):
        """Manually trigger the metrics sync for selected ads."""
        synced = 0
        for ad in queryset:
            try:
                result = AdService.sync_metrics_from_cache(str(ad.pk))
                if result['synced_impressions'] or result['synced_clicks']:
                    synced += 1
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Failed to sync ad metrics for %s', ad.id)
        self.message_user(request, f'Synced metrics for {synced} ad(s).')

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AdService.invalidate_ad_cache()


@admin.register(AdvertisementArea)
class AdvertisementAreaAdmin(admin.ModelAdmin):
    list_display = ['name', 'state', 'district', 'city', 'is_active', 'sort_order']
    list_filter = ['is_active']
    search_fields = ['name', 'state', 'district', 'city', 'village', 'subdistrict']
    ordering = ['sort_order', 'name']
    list_editable = ['is_active', 'sort_order']
    list_per_page = 50
    show_full_result_count = False


@admin.register(AdvertisementPricing)
class AdvertisementPricingAdmin(admin.ModelAdmin):
    list_display = ['ad_type', 'area', 'duration_days', 'price', 'currency', 'is_active']
    list_filter = ['ad_type', 'is_active', 'duration_days']
    search_fields = ['area__name']
    ordering = ['ad_type', 'area__name', 'duration_days']
    list_editable = ['is_active']
    list_per_page = 50
    autocomplete_fields = ['area']
    list_select_related = ['area']
    show_full_result_count = False


@admin.register(AdvertisementBooking)
class AdvertisementBookingAdmin(admin.ModelAdmin):
    list_display = [
        'advertiser_name',
        'phone',
        'business_name',
        'ad_type',
        'area',
        'duration_days',
        'quoted_price',
        'status',
        'created_at',
    ]
    list_filter = ['status', 'ad_type', 'created_at']
    search_fields = ['advertiser_name', 'phone', 'business_name']
    readonly_fields = ['quoted_price', 'whatsapp_url', 'created_at', 'updated_at']
    ordering = ['-created_at']
    list_editable = ['status']
    list_per_page = 50
    show_full_result_count = False
    list_select_related = ['area']
    autocomplete_fields = ['area']

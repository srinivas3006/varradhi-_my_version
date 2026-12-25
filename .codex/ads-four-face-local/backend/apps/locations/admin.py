from django.contrib import admin

from apps.locations.models import District, LocationAlias, LocationImportBatch, State, Subdistrict, Village


class ActiveToggleMixin:
    actions = ['activate_selected', 'deactivate_selected']

    @admin.action(description='Activate selected rows')
    def activate_selected(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} row(s) activated.')

    @admin.action(description='Deactivate selected rows')
    def deactivate_selected(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} row(s) deactivated.')


@admin.register(State)
class StateAdmin(ActiveToggleMixin, admin.ModelAdmin):
    list_display = ['name_en', 'name_te', 'slug', 'code', 'lgd_state_code', 'is_active', 'sort_order', 'updated_at']
    list_filter = ['is_active']
    search_fields = ['name_en', 'name_te', 'slug', 'code', 'lgd_state_code']
    prepopulated_fields = {'slug': ('name_en',)}
    list_editable = ['is_active', 'sort_order']
    ordering = ['sort_order', 'name_en']
    readonly_fields = ['id', 'created_at', 'updated_at']
    list_per_page = 50
    show_full_result_count = False


@admin.register(District)
class DistrictAdmin(ActiveToggleMixin, admin.ModelAdmin):
    list_display = ['name_en', 'state', 'name_te', 'slug', 'code', 'lgd_district_code', 'is_active', 'sort_order', 'updated_at']
    list_filter = ['is_active']
    search_fields = ['name_en', 'name_te', 'slug', 'code', 'lgd_district_code', 'state__name_en']
    autocomplete_fields = ['state']
    prepopulated_fields = {'slug': ('name_en',)}
    list_editable = ['is_active', 'sort_order']
    ordering = ['state__sort_order', 'sort_order', 'name_en']
    readonly_fields = ['id', 'created_at', 'updated_at']
    list_select_related = ['state']
    list_per_page = 50
    show_full_result_count = False


@admin.register(Subdistrict)
class SubdistrictAdmin(ActiveToggleMixin, admin.ModelAdmin):
    list_display = ['name_en', 'district', 'state_name', 'name_te', 'slug', 'code', 'lgd_subdistrict_code', 'is_active', 'sort_order', 'updated_at']
    list_filter = ['is_active']
    search_fields = ['name_en', 'name_te', 'slug', 'code', 'lgd_subdistrict_code', 'district__name_en', 'district__state__name_en']
    autocomplete_fields = ['district']
    prepopulated_fields = {'slug': ('name_en',)}
    list_editable = ['is_active', 'sort_order']
    ordering = ['district__state__sort_order', 'district__sort_order', 'sort_order', 'name_en']
    readonly_fields = ['id', 'created_at', 'updated_at']
    list_select_related = ['district', 'district__state']
    list_per_page = 50
    show_full_result_count = False

    @admin.display(description='State')
    def state_name(self, obj):
        return obj.district.state.name_en


@admin.register(Village)
class VillageAdmin(ActiveToggleMixin, admin.ModelAdmin):
    list_display = ['name_en', 'subdistrict', 'district_name', 'state_name', 'pincode', 'lgd_village_code', 'is_active', 'sort_order', 'updated_at']
    list_filter = ['is_active']
    search_fields = [
        'name_en',
        'name_te',
        'slug',
        'pincode',
        'lgd_village_code',
        'subdistrict__name_en',
        'subdistrict__district__name_en',
        'subdistrict__district__state__name_en',
    ]
    autocomplete_fields = ['subdistrict']
    prepopulated_fields = {'slug': ('name_en',)}
    list_editable = ['is_active', 'sort_order']
    ordering = ['subdistrict__district__state__sort_order', 'subdistrict__district__sort_order', 'subdistrict__sort_order', 'sort_order', 'name_en']
    readonly_fields = ['id', 'created_at', 'updated_at']
    list_select_related = ['subdistrict', 'subdistrict__district', 'subdistrict__district__state']
    list_per_page = 50
    show_full_result_count = False

    @admin.display(description='District')
    def district_name(self, obj):
        return obj.subdistrict.district.name_en

    @admin.display(description='State')
    def state_name(self, obj):
        return obj.subdistrict.district.state.name_en


@admin.register(LocationAlias)
class LocationAliasAdmin(ActiveToggleMixin, admin.ModelAdmin):
    list_display = ['alias', 'normalized_alias', 'language', 'target_display', 'is_active', 'updated_at']
    list_filter = ['language', 'is_active']
    search_fields = ['alias', 'normalized_alias', 'state__name_en', 'district__name_en', 'subdistrict__name_en', 'village__name_en']
    autocomplete_fields = ['state', 'district', 'subdistrict', 'village']
    readonly_fields = ['id', 'normalized_alias', 'created_at', 'updated_at']
    ordering = ['normalized_alias']
    list_per_page = 50
    show_full_result_count = False

    @admin.display(description='Target')
    def target_display(self, obj):
        return obj.state or obj.district or obj.subdistrict or obj.village


@admin.register(LocationImportBatch)
class LocationImportBatchAdmin(admin.ModelAdmin):
    list_display = ['source_name', 'source_file_name', 'status', 'total_rows', 'imported_rows', 'failed_rows', 'created_at', 'completed_at']
    list_filter = ['status', 'source_name', 'created_at']
    search_fields = ['source_name', 'source_file_name', 'error_summary']
    readonly_fields = [
        'id',
        'source_name',
        'source_file_name',
        'total_rows',
        'imported_rows',
        'failed_rows',
        'status',
        'error_summary',
        'failed_row_details',
        'metadata',
        'created_by',
        'created_at',
        'updated_at',
        'completed_at',
    ]
    ordering = ['-created_at']
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request):
        return False

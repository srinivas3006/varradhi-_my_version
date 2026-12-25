from rest_framework import serializers

from apps.locations.models import District, LocationAlias, LocationImportBatch, State, Subdistrict, Village


class StateSerializer(serializers.ModelSerializer):
    class Meta:
        model = State
        fields = ['id', 'name_en', 'name_te', 'slug', 'code', 'sort_order']


class StateAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = State
        fields = [
            'id',
            'name_en',
            'name_te',
            'slug',
            'code',
            'lgd_state_code',
            'is_active',
            'sort_order',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class DistrictSerializer(serializers.ModelSerializer):
    state = StateSerializer(read_only=True)

    class Meta:
        model = District
        fields = ['id', 'state', 'name_en', 'name_te', 'slug', 'code', 'sort_order']


class DistrictAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = [
            'id',
            'state',
            'name_en',
            'name_te',
            'slug',
            'code',
            'lgd_district_code',
            'is_active',
            'sort_order',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class SubdistrictSerializer(serializers.ModelSerializer):
    district = DistrictSerializer(read_only=True)

    class Meta:
        model = Subdistrict
        fields = ['id', 'district', 'name_en', 'name_te', 'slug', 'code', 'sort_order']


class SubdistrictAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subdistrict
        fields = [
            'id',
            'district',
            'name_en',
            'name_te',
            'slug',
            'code',
            'lgd_subdistrict_code',
            'is_active',
            'sort_order',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class VillageSerializer(serializers.ModelSerializer):
    subdistrict = SubdistrictSerializer(read_only=True)

    class Meta:
        model = Village
        fields = [
            'id',
            'subdistrict',
            'name_en',
            'name_te',
            'slug',
            'pincode',
            'latitude',
            'longitude',
            'sort_order',
        ]


class VillageAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Village
        fields = [
            'id',
            'subdistrict',
            'name_en',
            'name_te',
            'slug',
            'pincode',
            'lgd_village_code',
            'latitude',
            'longitude',
            'is_active',
            'sort_order',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class LocationSearchResultSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['state', 'district', 'subdistrict', 'village'])
    id = serializers.UUIDField()
    name_en = serializers.CharField()
    name_te = serializers.CharField(allow_blank=True)
    slug = serializers.CharField()
    state = serializers.CharField(allow_blank=True)
    district = serializers.CharField(allow_blank=True)
    subdistrict = serializers.CharField(allow_blank=True)
    pincode = serializers.CharField(allow_blank=True)


class LocationAliasAdminSerializer(serializers.ModelSerializer):
    target_type = serializers.SerializerMethodField()
    target_id = serializers.SerializerMethodField()
    target_name = serializers.SerializerMethodField()

    class Meta:
        model = LocationAlias
        fields = [
            'id',
            'state',
            'district',
            'subdistrict',
            'village',
            'target_type',
            'target_id',
            'target_name',
            'alias',
            'normalized_alias',
            'language',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'normalized_alias', 'target_type', 'target_id', 'target_name', 'created_at', 'updated_at']

    def _target(self, obj):
        if obj.state_id:
            return 'state', obj.state
        if obj.district_id:
            return 'district', obj.district
        if obj.subdistrict_id:
            return 'subdistrict', obj.subdistrict
        if obj.village_id:
            return 'village', obj.village
        return '', None

    def get_target_type(self, obj) -> str:
        target_type, _target = self._target(obj)
        return target_type

    def get_target_id(self, obj) -> str | None:
        _target_type, target = self._target(obj)
        target_id = getattr(target, 'id', None)
        return str(target_id) if target_id else None

    def get_target_name(self, obj) -> str:
        _target_type, target = self._target(obj)
        return getattr(target, 'name_en', '') or ''


class LocationImportBatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = LocationImportBatch
        fields = [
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
            'created_at',
            'updated_at',
            'completed_at',
        ]

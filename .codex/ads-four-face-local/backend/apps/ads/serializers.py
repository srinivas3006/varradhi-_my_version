from rest_framework import serializers
from django.conf import settings
from django.utils import timezone
from apps.ugc.validators.media_validator import validate_uploaded_media
from drf_spectacular.utils import extend_schema_field

from .models import AdBanner, AdvertisementArea, AdvertisementBooking, AdvertisementPricing
from .services import AdService, AdvertisementBookingService


class AdBannerSerializer(serializers.ModelSerializer):
    presentation_mode = serializers.ChoiceField(choices=AdBanner.PresentationMode.choices, read_only=True, required=False)
    faces = serializers.SerializerMethodField(required=False)
    tracking = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    video_url = serializers.SerializerMethodField()
    ctr = serializers.FloatField(read_only=True)
    area = serializers.SerializerMethodField()

    class Meta:
        model = AdBanner
        fields = [
            'id', 'image_url', 'video_url', 'destination_url',
            'ad_type', 'placement_zone', 'target_scope', 'area',
            'display_frequency', 'display_duration_seconds',
            'daily_max_impressions_per_user', 'ctr',
            'tracking', 'start_date', 'end_date', 'presentation_mode', 'faces',
        ]

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_tracking(self, obj):
        return (self.context.get('exposures') or {}).get(str(obj.pk))

    @extend_schema_field(serializers.DictField(child=serializers.URLField()))
    def get_faces(self, obj):
        return ((self.get_tracking(obj) or {}).get('creative') or {}).get('faces', {})

    @extend_schema_field({'type': 'string', 'format': 'uri', 'nullable': True})
    def get_image_url(self, obj):
        creative = (self.get_tracking(obj) or {}).get('creative')
        if creative:
            return creative['image_url']
        return obj.resolved_image_url or None

    @extend_schema_field({'type': 'string', 'format': 'uri', 'nullable': True})
    def get_video_url(self, obj):
        creative = (self.get_tracking(obj) or {}).get('creative')
        if creative:
            return creative['video_url']
        return obj.resolved_video_url or None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        creative = (self.get_tracking(instance) or {}).get('creative')
        if creative:
            data['destination_url'] = creative['destination_url']
        if (creative or {}).get('presentation_mode') == 'four_faces':
            data['presentation_mode'] = 'four_faces'
            data['faces'] = (creative or {}).get('faces', {})
        else:
            data.pop('presentation_mode', None)
            data.pop('faces', None)
        return data

    @extend_schema_field({
        'type': 'object',
        'nullable': True,
        'properties': {
            'id': {'type': 'string', 'format': 'uuid'},
            'name': {'type': 'string'},
        },
    })
    def get_area(self, obj):
        area = getattr(obj, 'area', None)
        if not area:
            return None
        return {'id': str(area.id), 'name': area.name}


class AdBannerAdminSerializer(serializers.ModelSerializer):
    faces = serializers.SerializerMethodField()
    image_url = serializers.URLField(required=False, allow_blank=True)
    video_url = serializers.URLField(required=False, allow_blank=True)
    image_upload = serializers.ImageField(source='image', required=False, write_only=True)
    video_upload = serializers.FileField(source='video_file', required=False, write_only=True)
    impression_count = serializers.SerializerMethodField()
    click_count = serializers.SerializerMethodField()
    ctr = serializers.SerializerMethodField()
    is_running = serializers.SerializerMethodField()
    effective_status = serializers.SerializerMethodField()
    area_id = serializers.PrimaryKeyRelatedField(
        source='area',
        queryset=AdvertisementArea.objects.filter(is_active=True),
        required=False,
        allow_null=True,
        write_only=True,
    )
    area = serializers.SerializerMethodField()

    class Meta:
        model = AdBanner
        fields = [
            'id', 'campaign', 'title', 'presentation_mode', 'faces', 'image_url', 'image_upload', 'video_url', 'video_upload', 'destination_url', 'ad_type',
            'placement_zone', 'target_scope', 'area', 'area_id', 'display_frequency', 'is_active',
            'is_running', 'effective_status',
            'display_duration_seconds', 'daily_max_impressions_per_user', 'start_date', 'end_date', 'impression_count', 'click_count',
            'ctr', 'created_at', 'updated_at', 'deleted_at',
            'viewable_impression_count', 'verified_impression_count', 'legacy_impression_count', 'metrics_reset_at',
        ]
        read_only_fields = [
            'id', 'impression_count', 'click_count', 'is_running', 'effective_status',
            'created_at', 'updated_at',
            'viewable_impression_count', 'verified_impression_count', 'legacy_impression_count', 'metrics_reset_at',
        ]

    @extend_schema_field({
        'type': 'object',
        'nullable': True,
        'properties': {
            'id': {'type': 'string', 'format': 'uuid'},
            'name': {'type': 'string'},
            'state': {'type': 'string'},
            'district': {'type': 'string'},
            'city': {'type': 'string'},
            'village': {'type': 'string'},
            'subdistrict': {'type': 'string'},
        },
    })
    def get_area(self, obj):
        area = getattr(obj, 'area', None)
        if not area:
            return None
        return {
            'id': str(area.id),
            'name': area.name,
            'state': area.state,
            'district': area.district,
            'city': area.city,
            'village': area.village,
            'subdistrict': area.subdistrict,
        }

    def _live_metrics(self, obj):
        metrics = self.context.get('ad_metrics') if self.context else None
        if metrics is None:
            metrics = getattr(self, '_resolved_ad_metrics', None)
            if metrics is None:
                metrics = AdService.live_metrics_for_ads([obj])
                self._resolved_ad_metrics = metrics
        return metrics.get(str(obj.id), {
            'impression_count': int(obj.impression_count or 0),
            'click_count': int(obj.click_count or 0),
            'ctr': obj.ctr,
        })

    @extend_schema_field(serializers.DictField(child=serializers.URLField()))
    def get_faces(self, obj):
        if obj._state.adding:
            return {}
        return {row.face: row.resolved_image_url for row in obj.faces.all()}

    @extend_schema_field(serializers.IntegerField())
    def get_impression_count(self, obj):
        return self._live_metrics(obj)['impression_count']

    @extend_schema_field(serializers.IntegerField())
    def get_click_count(self, obj):
        return self._live_metrics(obj)['click_count']

    @extend_schema_field(serializers.FloatField())
    def get_ctr(self, obj):
        return self._live_metrics(obj)['ctr']

    @extend_schema_field(serializers.BooleanField())
    def get_is_running(self, obj):
        if obj.campaign_id:
            from .campaigns import operational
            return obj.is_running and operational(obj.campaign)
        return obj.is_running

    @extend_schema_field(serializers.ChoiceField(choices=['disabled', 'scheduled', 'running', 'expired', 'campaign_blocked']))
    def get_effective_status(self, obj):
        if not obj.is_active:
            return 'disabled'
        now = timezone.now()
        if obj.start_date and now < obj.start_date:
            return 'scheduled'
        if obj.end_date and now > obj.end_date:
            return 'expired'
        if obj.campaign_id and not self.get_is_running(obj):
            return 'campaign_blocked'
        return 'running'

    def validate(self, attrs):
        target_scope = attrs.get('target_scope', getattr(self.instance, 'target_scope', AdBanner.TargetScope.GLOBAL))
        area = attrs.get('area', getattr(self.instance, 'area', None))
        if target_scope == AdBanner.TargetScope.AREA and not area:
            raise serializers.ValidationError({'area_id': 'area_id is required for area-targeted ads.'})
        if target_scope == AdBanner.TargetScope.GLOBAL:
            attrs['area'] = None
        ad_type = attrs.get('ad_type', getattr(self.instance, 'ad_type', AdBanner.AdType.BANNER))
        mode = attrs.get('presentation_mode', getattr(self.instance, 'presentation_mode', 'single_image'))
        if mode == 'four_faces':
            if ad_type != 'three_d':
                raise serializers.ValidationError({'presentation_mode': 'Four-face presentation requires three_d format.'})
            if self.instance and self.instance.variants.exists():
                raise serializers.ValidationError({'presentation_mode': 'Four-face creatives cannot have variants.'})
            active = attrs.get('is_active', getattr(self.instance, 'is_active', True))
            if active and (not self.instance or self.instance.faces.count() != 4):
                raise serializers.ValidationError({'is_active': 'Upload all four faces before enabling this creative.'})
        image = attrs.get('image', getattr(self.instance, 'image', None))
        image_url = attrs.get('image_url', getattr(self.instance, 'image_url', ''))
        uploaded_video_file = attrs.get('video_file')
        video_file = uploaded_video_file or getattr(self.instance, 'video_file', None)
        video_url = attrs.get('video_url', getattr(self.instance, 'video_url', ''))
        if uploaded_video_file:
            validation = validate_uploaded_media(uploaded_video_file, 'VIDEO')
            if not validation.valid:
                raise serializers.ValidationError({'video_upload': validation.errors})
        if ad_type == AdBanner.AdType.VIDEO and not (video_url or video_file):
            raise serializers.ValidationError({'video_url': 'video_url or video_upload is required for video ads.'})
        if ad_type != AdBanner.AdType.VIDEO and not (image_url or image):
            raise serializers.ValidationError({'image_url': 'image_url or image_upload is required for non-video ads.'})
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['image_url'] = instance.resolved_image_url or None
        data['video_url'] = instance.resolved_video_url or None
        return data


class AdCreativeFaceSerializer(serializers.Serializer):
    image_upload = serializers.ImageField(required=False, write_only=True)
    image_url = serializers.URLField(required=False, max_length=1000)

    def validate(self, attrs):
        if len(attrs) != 1:
            raise serializers.ValidationError('Provide exactly one image_upload or image_url.')
        if 'image_url' in attrs and not attrs['image_url'].startswith(('http://', 'https://')):
            raise serializers.ValidationError({'image_url': 'Only HTTP and HTTPS URLs are supported.'})
        if attrs.get('image_upload'):
            result = validate_uploaded_media(attrs['image_upload'], 'IMAGE')
            if not result.valid:
                raise serializers.ValidationError({'image_upload': result.errors})
        return attrs


class AdEventSerializer(serializers.Serializer):
    """Track impression or click event from Flutter app."""
    ad_id = serializers.UUIDField()
    event_type = serializers.ChoiceField(choices=['impression', 'viewability', 'click', 'dismiss', 'skip', 'hide',
        'video_start', 'video_25', 'video_50', 'video_75', 'video_complete', 'video_error', 'video_watch'])
    video_duration_ms = serializers.IntegerField(required=False, min_value=1, max_value=86400000)
    position_ms = serializers.IntegerField(required=False, min_value=0, max_value=86400000)
    watch_time_ms = serializers.IntegerField(required=False, min_value=0, max_value=86400000)
    exposure_id = serializers.UUIDField(required=False)
    tracking_version = serializers.ChoiceField(choices=[1, 2], required=False, default=1)
    placement_zone = serializers.ChoiceField(choices=AdBanner.PlacementZone.choices, required=False)
    visible_fraction = serializers.FloatField(required=False, min_value=0, max_value=1)
    visible_duration_ms = serializers.IntegerField(required=False, min_value=0, max_value=86400000)

    def validate_visible_fraction(self, value):
        import math
        if not math.isfinite(value):
            raise serializers.ValidationError('Must be a finite fraction between 0 and 1.')
        return value

    def validate(self, attrs):
        if (attrs['tracking_version'] == 2 or settings.ADS_REQUIRE_EXPOSURE_IDS) and not attrs.get('exposure_id'):
            raise serializers.ValidationError({'exposure_id': 'Tracking v2 requires an exposure ID.'})
        return attrs


class AdDecisionRequestSerializer(serializers.Serializer):
    """Ask backend whether an ad should be rendered for a specific app slot."""
    placement_zone = serializers.ChoiceField(
        choices=AdBanner.PlacementZone.choices,
        required=False,
        default=AdBanner.PlacementZone.FEED,
    )
    tracking_version = serializers.ChoiceField(choices=[1, 2], required=False, default=1)
    supports_four_face_3d = serializers.BooleanField(required=False, default=False)
    zone = serializers.ChoiceField(choices=AdBanner.PlacementZone.choices, required=False, write_only=True)
    slot = serializers.CharField(max_length=80, required=False, allow_blank=True, default='')
    content_index = serializers.IntegerField(required=False, min_value=0, allow_null=True)
    ad_type = serializers.ChoiceField(choices=AdBanner.AdType.choices, required=False, allow_blank=True)
    supported_ad_types = serializers.ListField(
        child=serializers.ChoiceField(choices=AdBanner.AdType.choices),
        required=False, allow_empty=False, max_length=len(AdBanner.AdType.choices),
        help_text='Optional host capability constraint. Do not combine with nonblank ad_type.',
    )
    limit = serializers.IntegerField(required=False, min_value=1, max_value=10, default=1)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    district = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    city = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    subdistrict = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    village = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    area_id = serializers.UUIDField(required=False, allow_null=True)
    scope = serializers.ChoiceField(choices=['main', 'local'], required=False, default='main')
    language = serializers.CharField(max_length=10, required=False, allow_blank=True, default='')
    lang = serializers.CharField(max_length=10, required=False, allow_blank=True, write_only=True)
    category = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')

    def validate(self, attrs):
        attrs['placement_zone'] = attrs.get('zone') or attrs.get('placement_zone') or AdBanner.PlacementZone.FEED
        attrs['language'] = attrs.get('lang') or attrs.get('language') or ''
        attrs['area_id'] = str(attrs.get('area_id') or '')
        if attrs['supports_four_face_3d'] and attrs['tracking_version'] != 2:
            raise serializers.ValidationError({'supports_four_face_3d': 'Four-face presentation requires tracking v2.'})
        if attrs.get('ad_type') == '':
            attrs.pop('ad_type', None)
        if 'supported_ad_types' in attrs:
            if attrs.get('ad_type'):
                raise serializers.ValidationError({
                    'supported_ad_types': 'Use either ad_type or supported_ad_types, not both.',
                })
            attrs['supported_ad_types'] = list(dict.fromkeys(attrs['supported_ad_types']))
        return attrs


class AdDecisionSerializer(serializers.Serializer):
    fallback = serializers.DictField(required=False)
    should_show = serializers.BooleanField()
    reason = serializers.CharField()
    slot = serializers.CharField(allow_blank=True)
    placement_zone = serializers.CharField()
    content_index = serializers.IntegerField(allow_null=True)
    ads = AdBannerSerializer(many=True)
    frequency = serializers.DictField()
    tracking = serializers.DictField()


class AdvertisementAreaSerializer(serializers.ModelSerializer):
    coverage_level = serializers.CharField(read_only=True)

    class Meta:
        model = AdvertisementArea
        fields = [
            'id',
            'name',
            'state',
            'district',
            'city',
            'village',
            'subdistrict',
            'coverage_level',
            'sort_order',
        ]
        read_only_fields = fields


class AdvertisementAreaAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvertisementArea
        fields = [
            'id',
            'name',
            'state',
            'district',
            'city',
            'village',
            'subdistrict',
            'is_active',
            'sort_order',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class AdvertisementPricingAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvertisementPricing
        fields = [
            'id',
            'ad_type',
            'area',
            'duration_days',
            'price',
            'currency',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class AdvertisementBookingAdminSerializer(serializers.ModelSerializer):
    area = AdvertisementAreaSerializer(read_only=True)

    class Meta:
        model = AdvertisementBooking
        fields = [
            'id',
            'advertiser_name',
            'phone',
            'business_name',
            'ad_type',
            'coverage_scope',
            'ad_format',
            'area',
            'duration_days',
            'quoted_price',
            'currency',
            'message',
            'admin_notes',
            'status',
            'whatsapp_url',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'advertiser_name',
            'phone',
            'business_name',
            'ad_type',
            'coverage_scope',
            'ad_format',
            'area',
            'duration_days',
            'quoted_price',
            'currency',
            'message',
            'whatsapp_url',
            'created_at',
            'updated_at',
        ]


class AdvertisementBookingActionSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, max_length=2000, default='')


class AdvertisementPricingQuoteSerializer(serializers.Serializer):
    ad_type = serializers.ChoiceField(choices=AdvertisementPricing.AdType.choices)
    area_id = serializers.UUIDField(required=False, allow_null=True, write_only=True)
    area = serializers.SerializerMethodField(read_only=True)
    duration_days = serializers.IntegerField(min_value=1)
    price = serializers.SerializerMethodField(read_only=True)
    currency = serializers.CharField(read_only=True)

    def validate(self, attrs):
        ad_type = attrs['ad_type']
        area_id = attrs.get('area_id')
        area = None
        if ad_type == AdvertisementPricing.AdType.LOCAL:
            if not area_id:
                raise serializers.ValidationError({'area_id': 'area_id is required for local advertisements.'})
            try:
                area = AdvertisementArea.objects.get(id=area_id, is_active=True)
            except AdvertisementArea.DoesNotExist:
                raise serializers.ValidationError({'area_id': 'Active advertisement area not found.'})
        attrs['area'] = area
        pricing = AdvertisementBookingService.get_pricing(
            ad_type=ad_type,
            area=area,
            duration_days=attrs['duration_days'],
        )
        if pricing is None:
            raise AdvertisementPricing.DoesNotExist
        attrs['pricing'] = pricing
        return attrs

    def to_representation(self, instance):
        return {
            'ad_type': instance.ad_type,
            'area': self.get_area(instance),
            'duration_days': instance.duration_days,
            'price': self.get_price(instance),
            'currency': instance.currency,
        }

    @extend_schema_field({'type': 'object', 'nullable': True, 'properties': {'id': {'type': 'string', 'format': 'uuid'}, 'name': {'type': 'string'}}})
    def get_area(self, obj):
        area = obj.area
        return {'id': str(area.id), 'name': area.name} if area else None

    @extend_schema_field({'type': 'string', 'format': 'decimal'})
    def get_price(self, obj):
        return f'{obj.price:.2f}'


class AdvertisementPricingOptionSerializer(serializers.ModelSerializer):
    price = serializers.SerializerMethodField()

    class Meta:
        model = AdvertisementPricing
        fields = ['duration_days', 'price', 'currency']

    @extend_schema_field({'type': 'string', 'format': 'decimal'})
    def get_price(self, obj):
        return f'{obj.price:.2f}'


class AdvertisementBookingCreateSerializer(serializers.Serializer):
    advertiser_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20)
    business_name = serializers.CharField(max_length=150)
    ad_type = serializers.ChoiceField(choices=AdvertisementPricing.AdType.choices, required=False)
    scope = serializers.ChoiceField(choices=AdvertisementBooking.CoverageScope.choices, required=False)
    ad_format = serializers.ChoiceField(choices=AdBanner.AdType.choices, required=False, default=AdBanner.AdType.BANNER)
    area_id = serializers.UUIDField(required=False, allow_null=True)
    duration_days = serializers.IntegerField(min_value=1)
    message = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        ad_type = attrs.get('ad_type')
        scope = attrs.get('scope')
        scope_was_provided = bool(scope)
        if not ad_type and not scope:
            raise serializers.ValidationError({'scope': 'scope or ad_type is required.'})
        if not scope:
            scope = (
                AdvertisementBooking.CoverageScope.GLOBAL
                if ad_type == AdvertisementPricing.AdType.MAIN
                else AdvertisementBooking.CoverageScope.LOCAL
            )
        expected_ad_type = (
            AdvertisementPricing.AdType.MAIN
            if scope == AdvertisementBooking.CoverageScope.GLOBAL
            else AdvertisementPricing.AdType.LOCAL
        )
        if ad_type and ad_type != expected_ad_type:
            raise serializers.ValidationError({'ad_type': f'ad_type must be {expected_ad_type} for {scope} scope.'})
        ad_type = expected_ad_type
        area_id = attrs.get('area_id')
        area = None
        if scope != AdvertisementBooking.CoverageScope.GLOBAL:
            if not area_id:
                raise serializers.ValidationError({'area_id': f'area_id is required for {scope} advertisements.'})
            try:
                area = AdvertisementArea.objects.get(id=area_id, is_active=True)
            except AdvertisementArea.DoesNotExist:
                raise serializers.ValidationError({'area_id': 'Active advertisement area not found.'})
            if not scope_was_provided and area.coverage_level == 'state':
                scope = AdvertisementBooking.CoverageScope.STATE
            if scope == AdvertisementBooking.CoverageScope.STATE and area.coverage_level != 'state':
                raise serializers.ValidationError({'area_id': 'Select a state-level advertisement area.'})
            if scope == AdvertisementBooking.CoverageScope.LOCAL and area.coverage_level == 'state':
                raise serializers.ValidationError({'area_id': 'Select a district, city, subdistrict, or village area.'})
        attrs['ad_type'] = ad_type
        attrs['scope'] = scope
        attrs['area'] = area
        pricing = AdvertisementBookingService.get_pricing(
            ad_type=ad_type,
            area=area,
            duration_days=attrs['duration_days'],
        )
        if pricing is None:
            raise AdvertisementPricing.DoesNotExist
        attrs['pricing'] = pricing
        return attrs

    def create(self, validated_data):
        validated_data.pop('area_id', None)
        validated_data.pop('pricing', None)
        validated_data['coverage_scope'] = validated_data.pop('scope')
        return AdvertisementBookingService.create_booking(**validated_data)


class AdvertisementBookingResponseSerializer(serializers.ModelSerializer):
    scope = serializers.CharField(source='coverage_scope', read_only=True)
    area = AdvertisementAreaSerializer(read_only=True)

    class Meta:
        model = AdvertisementBooking
        fields = [
            'id', 'status', 'scope', 'ad_format', 'ad_type', 'area',
            'duration_days', 'quoted_price', 'currency', 'whatsapp_url',
        ]
        read_only_fields = fields


class AdCampaignHealthSerializer(serializers.Serializer):
    active_ads = serializers.IntegerField()
    running_ads = serializers.IntegerField()
    total_impressions = serializers.IntegerField()
    total_clicks = serializers.IntegerField()
    ctr = serializers.FloatField()
    fill_rate = serializers.FloatField(allow_null=True)
    delivery = serializers.DictField()
    top_campaigns = serializers.ListField(child=serializers.DictField())
    low_performing_campaigns = serializers.ListField(child=serializers.DictField())
    geo_performance = serializers.ListField(child=serializers.DictField())
    recommendation_ad_ratio = serializers.DictField()

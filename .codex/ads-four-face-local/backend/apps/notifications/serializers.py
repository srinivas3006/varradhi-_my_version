from rest_framework import serializers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field

from .models import GuestDeviceSession, Notification, NotificationLog, NotificationPreference, NotificationSubscription, UserNotification
from .services import NotificationService, NotificationTargetingService


class NotificationCreateSerializer(serializers.ModelSerializer):
    """Admin creates a notification."""

    target_scope = serializers.CharField(required=False, write_only=True)
    category_id = serializers.UUIDField(required=False, write_only=True)
    category_slug = serializers.CharField(required=False, allow_blank=True, max_length=100, write_only=True)
    state_id = serializers.UUIDField(required=False, write_only=True)
    district_id = serializers.UUIDField(required=False, write_only=True)
    subdistrict_id = serializers.UUIDField(required=False, write_only=True)
    village_id = serializers.UUIDField(required=False, write_only=True)
    state = serializers.CharField(required=False, allow_blank=True, max_length=100, write_only=True)
    district = serializers.CharField(required=False, allow_blank=True, max_length=100, write_only=True)
    city = serializers.CharField(required=False, allow_blank=True, max_length=100, write_only=True)
    village = serializers.CharField(required=False, allow_blank=True, max_length=150, write_only=True)
    subdistrict = serializers.CharField(required=False, allow_blank=True, max_length=150, write_only=True)

    class Meta:
        model = Notification
        fields = [
            'title',
            'body',
            'image_url',
            'notification_type',
            'deep_link',
            'target_type',
            'target_data',
            'scheduled_at',
            'target_scope',
            'category_id',
            'category_slug',
            'state_id',
            'district_id',
            'subdistrict_id',
            'village_id',
            'state',
            'district',
            'city',
            'village',
            'subdistrict',
        ]

    def validate(self, attrs):
        targeting_fields = {
            'category_id',
            'category_slug',
            'state_id',
            'district_id',
            'subdistrict_id',
            'village_id',
            'state',
            'district',
            'city',
            'village',
            'subdistrict',
        }
        target_scope_supplied = 'target_scope' in attrs
        targeting_values_supplied = any(attrs.get(key) for key in targeting_fields)

        if targeting_values_supplied and not target_scope_supplied:
            raise serializers.ValidationError({
                'target_scope': 'target_scope is required when category or location targeting is supplied.'
            })

        if target_scope_supplied:
            target_scope = attrs.get('target_scope', NotificationTargetingService.TARGET_SCOPE_ALL)
            location_supplied = any(
                attrs.get(key)
                for key in ('state_id', 'district_id', 'subdistrict_id', 'village_id', 'state', 'district', 'city', 'village', 'subdistrict')
            )
            category_supplied = bool(attrs.get('category_id') or attrs.get('category_slug'))

            if target_scope in {
                NotificationTargetingService.TARGET_SCOPE_LOCATION,
                NotificationTargetingService.TARGET_SCOPE_CATEGORY_LOCATION,
            } and not location_supplied:
                raise serializers.ValidationError({
                    'target_scope': 'Location targeting requires at least one location field.'
                })
            if target_scope in {
                NotificationTargetingService.TARGET_SCOPE_CATEGORY,
                NotificationTargetingService.TARGET_SCOPE_CATEGORY_LOCATION,
            } and not category_supplied:
                raise serializers.ValidationError({
                    'target_scope': 'Category targeting requires category_id or category_slug.'
                })

            target_type, target_data = NotificationTargetingService.resolve_admin_target(
                target_scope=attrs.pop('target_scope'),
                category_id=str(attrs.pop('category_id', '') or ''),
                category_slug=attrs.pop('category_slug', ''),
                state_id=str(attrs.pop('state_id', '') or ''),
                district_id=str(attrs.pop('district_id', '') or ''),
                subdistrict_id=str(attrs.pop('subdistrict_id', '') or ''),
                village_id=str(attrs.pop('village_id', '') or ''),
                state=attrs.pop('state', ''),
                district=attrs.pop('district', ''),
                city=attrs.pop('city', ''),
                village=attrs.pop('village', ''),
                subdistrict=attrs.pop('subdistrict', ''),
            )
            attrs['target_type'] = target_type
            attrs['target_data'] = target_data
            return attrs

        target_type = attrs.get('target_type')
        target_data = attrs.get('target_data', {})

        if target_type == Notification.TargetType.SEGMENT:
            if not target_data.get('user_ids'):
                raise serializers.ValidationError({
                    'target_data': 'user_ids list is required for segment targeting.'
                })

        if target_type == Notification.TargetType.SINGLE:
            if not target_data.get('user_id'):
                raise serializers.ValidationError({
                    'target_data': 'user_id is required for single user targeting.'
                })

        return attrs
    def validate_target_scope(self, value):
        value = (value or '').strip()
        if value not in NotificationTargetingService.VALID_TARGET_SCOPES:
            raise serializers.ValidationError('Invalid target_scope.')
        return value

    def validate_scheduled_at(self, value):
        from django.utils import timezone

        if value and value <= timezone.now():
            raise serializers.ValidationError('Scheduled time must be in the future.')
        return value


class NotificationTargetPreviewSerializer(serializers.Serializer):
    target_scope = serializers.CharField(default=NotificationTargetingService.TARGET_SCOPE_ALL)
    category_id = serializers.UUIDField(required=False)
    category_slug = serializers.CharField(required=False, allow_blank=True, max_length=100)
    state_id = serializers.UUIDField(required=False)
    district_id = serializers.UUIDField(required=False)
    subdistrict_id = serializers.UUIDField(required=False)
    village_id = serializers.UUIDField(required=False)
    state = serializers.CharField(required=False, allow_blank=True, max_length=100)
    district = serializers.CharField(required=False, allow_blank=True, max_length=100)
    city = serializers.CharField(required=False, allow_blank=True, max_length=100)
    village = serializers.CharField(required=False, allow_blank=True, max_length=150)
    subdistrict = serializers.CharField(required=False, allow_blank=True, max_length=150)

    def validate_target_scope(self, value):
        value = (value or '').strip()
        if value not in NotificationTargetingService.VALID_TARGET_SCOPES:
            raise serializers.ValidationError('Invalid target_scope.')
        return value
    def validate(self, attrs):
        target_scope = attrs.get('target_scope', NotificationTargetingService.TARGET_SCOPE_ALL)
        location_supplied = any(
            attrs.get(key)
            for key in ('state_id', 'district_id', 'subdistrict_id', 'village_id', 'state', 'district', 'city', 'village', 'subdistrict')
        )
        category_supplied = bool(attrs.get('category_id') or attrs.get('category_slug'))

        if target_scope in {
            NotificationTargetingService.TARGET_SCOPE_LOCATION,
            NotificationTargetingService.TARGET_SCOPE_CATEGORY_LOCATION,
        } and not location_supplied:
            raise serializers.ValidationError({
                'target_scope': 'Location targeting requires at least one location field.'
            })
        if target_scope in {
            NotificationTargetingService.TARGET_SCOPE_CATEGORY,
            NotificationTargetingService.TARGET_SCOPE_CATEGORY_LOCATION,
        } and not category_supplied:
            raise serializers.ValidationError({
                'target_scope': 'Category targeting requires category_id or category_slug.'
            })
        return attrs


class ApprovalNotificationOptionsSerializer(serializers.Serializer):
    send_push_notification = serializers.BooleanField(default=False, required=False)
    notification_title = serializers.CharField(required=False, allow_blank=True, max_length=200)
    notification_body = serializers.CharField(required=False, allow_blank=True, max_length=500)
    notification_type = serializers.ChoiceField(
        choices=Notification.NotificationType.choices,
        default=Notification.NotificationType.ALERT,
        required=False,
    )
    notification_target = serializers.ChoiceField(
        choices=[(target, target.title()) for target in sorted(NotificationTargetingService.VALID_TARGETS)],
        default=NotificationTargetingService.TARGET_ALL,
        required=False,
    )
    notification_state = serializers.CharField(required=False, allow_blank=True, max_length=100)
    notification_district = serializers.CharField(required=False, allow_blank=True, max_length=100)
    notification_city = serializers.CharField(required=False, allow_blank=True, max_length=100)
    notification_village = serializers.CharField(required=False, allow_blank=True, max_length=150)
    notification_subdistrict = serializers.CharField(required=False, allow_blank=True, max_length=150)

    def validate(self, attrs):
        if not attrs.get('send_push_notification', False):
            return attrs
        target = attrs.get('notification_target') or NotificationTargetingService.TARGET_ALL
        required_by_target = {
            NotificationTargetingService.TARGET_STATE: 'notification_state',
            NotificationTargetingService.TARGET_DISTRICT: 'notification_district',
            NotificationTargetingService.TARGET_CITY: 'notification_city',
            NotificationTargetingService.TARGET_VILLAGE: 'notification_village',
            NotificationTargetingService.TARGET_SUBDISTRICT: 'notification_subdistrict',
        }
        required_field = required_by_target.get(target)
        if required_field and not (attrs.get(required_field) or '').strip():
            raise serializers.ValidationError({required_field: f'{required_field} is required for {target} targeting.'})
        return attrs


class NotificationListSerializer(serializers.ModelSerializer):
    """Admin list view of sent notifications."""

    class Meta:
        model = Notification
        fields = [
            'id',
            'title',
            'body',
            'notification_type',
            'event_type',
            'content_type', 'content_id', 'content_slug', 'content_language', 'deep_link', 'image_url', 'expires_at',
            'target_type',
            'target_data',
            'status',
            'total_sent',
            'total_failed',
            'scheduled_at',
            'sent_at',
            'created_at',
        ]


class NotificationLogSerializer(serializers.ModelSerializer):
    fcm_token = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.STR)
    def get_fcm_token(self, obj):
        token = obj.fcm_token or ''
        return f'{token[:8]}...{token[-4:]}' if len(token) > 12 else '***'

    class Meta:
        model = NotificationLog
        fields = ['id', 'fcm_token', 'status', 'error_code', 'created_at']


class NotificationLogAdminSerializer(serializers.ModelSerializer):
    notification_id = serializers.UUIDField(source='notification.id', read_only=True)
    notification_title = serializers.CharField(source='notification.title', read_only=True)
    notification_type = serializers.CharField(source='notification.notification_type', read_only=True)
    user_id = serializers.UUIDField(source='device_session.user.id', read_only=True, allow_null=True)
    user_email = serializers.EmailField(source='device_session.user.email', read_only=True, allow_null=True)
    device_session_id = serializers.UUIDField(source='device_session.id', read_only=True, allow_null=True)
    device_type = serializers.CharField(source='device_session.device_type', read_only=True, allow_null=True)
    token_preview = serializers.SerializerMethodField()

    class Meta:
        model = NotificationLog
        fields = [
            'id',
            'notification_id',
            'notification_title',
            'notification_type',
            'user_id',
            'user_email',
            'device_session_id',
            'device_type',
            'token_preview',
            'status',
            'error_code',
            'error_message',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_token_preview(self, obj):
        token = obj.fcm_token or ''
        if not token:
            return ''
        return f'{token[:8]}...{token[-4:]}' if len(token) > 12 else '***'


class UserNotificationSerializer(serializers.ModelSerializer):
    content_type = serializers.CharField(source='notification.content_type', read_only=True)
    content_id = serializers.UUIDField(source='notification.content_id', read_only=True, allow_null=True)
    content_slug = serializers.CharField(source='notification.content_slug', read_only=True)
    notification_type = serializers.SerializerMethodField()
    delivery_category = serializers.CharField(source='notification.notification_type', read_only=True)
    event_type = serializers.CharField(source='notification.event_type', read_only=True)
    notification_id = serializers.UUIDField(source='notification.id', read_only=True)
    title = serializers.CharField(source='notification.title', read_only=True)
    body = serializers.CharField(source='notification.body', read_only=True)
    image_url = serializers.CharField(source='notification.image_url', read_only=True)
    deep_link = serializers.CharField(source='notification.deep_link', read_only=True)
    notification_created_at = serializers.DateTimeField(source='notification.created_at', read_only=True)

    class Meta:
        model = UserNotification
        fields = [
            'id',
            'notification_id',
            'title',
            'content_type', 'content_id', 'content_slug', 'notification_type', 'event_type', 'delivery_category',
            'body',
            'image_url',
            'deep_link',
            'is_read',
            'read_at',
            'notification_created_at',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_notification_type(self, obj):
        return obj.notification.event_type or obj.notification.notification_type


class GuestDeviceSessionSerializer(serializers.ModelSerializer):
    installation_secret = serializers.CharField(source='registration_secret', read_only=True, required=False)
    class Meta:
        model = GuestDeviceSession
        fields = [
            'id',
            'device_id',
            'installation_secret',
            'preferences',
            'device_name',
            'device_type',
            'app_version',
            'location_city',
            'location_state',
            'location_country',
            'location_district',
            'location_village',
            'location_subdistrict',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
            'is_active',
            'last_seen_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class GuestDeviceSessionRegisterSerializer(serializers.Serializer):
    installation_secret = serializers.CharField(required=False, write_only=True, max_length=128)
    preferences = serializers.JSONField(required=False)
    device_id = serializers.CharField(max_length=255)
    device_name = serializers.CharField(max_length=200, required=False, default='', allow_blank=True)
    device_type = serializers.ChoiceField(
        choices=GuestDeviceSession.DeviceType.choices,
        default=GuestDeviceSession.DeviceType.UNKNOWN,
        required=False,
    )
    app_version = serializers.CharField(max_length=50, required=False, default='', allow_blank=True)
    fcm_token = serializers.CharField(max_length=4096)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    country = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    district = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    village = serializers.CharField(max_length=150, required=False, allow_blank=True, allow_null=True)
    subdistrict = serializers.CharField(max_length=150, required=False, allow_blank=True, allow_null=True)
    state_id = serializers.UUIDField(required=False, allow_null=True)
    district_id = serializers.UUIDField(required=False, allow_null=True)
    subdistrict_id = serializers.UUIDField(required=False, allow_null=True)
    village_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_fcm_token(self, value):
        value = (value or '').strip()
        if not NotificationService.is_valid_fcm_token(value):
            raise serializers.ValidationError('Invalid FCM token.')
        return value

    def validate(self, attrs):
        for key in ('city', 'state', 'country', 'district', 'village', 'subdistrict'):
            if key in attrs and isinstance(attrs[key], str):
                attrs[key] = attrs[key].strip() or None
        return attrs

    def validate_preferences(self, value):
        serializer = NotificationPreferenceSerializer(data=value, partial=True)
        serializer.is_valid(raise_exception=True)
        return dict(serializer.data)


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        from .delivery_limits import effective_delivery_limits
        data = super().to_representation(instance)
        # Guest registration validates partial dictionaries through this serializer;
        # retain omitted/null input there instead of persisting resolved defaults.
        if isinstance(instance, NotificationPreference):
            data.update(effective_delivery_limits(instance))
        elif isinstance(instance, dict):
            for field in ('max_per_hour', 'max_per_day'):
                if field not in instance:
                    data.pop(field, None)
        return data

    class Meta:
        model = NotificationPreference
        fields = [
            'enabled',
            'content_language', 'articles', 'posters', 'quotes', 'ugc',
            'breaking_news',
            'live_news',
            'local_news',
            'sports',
            'politics',
            'entertainment',
            'business',
            'quiet_hours_start',
            'quiet_hours_end',
            'timezone',
            'max_per_hour',
            'max_per_day',
            'snoozed_until',
            'created_at',
            'updated_at',
        ]
        # Accept legacy payloads, but delivery limits are server-managed.
        read_only_fields = ['max_per_hour', 'max_per_day', 'created_at', 'updated_at']

    def validate_content_language(self, value):
        if value not in {'', 'en', 'te', 'hi'}:
            raise serializers.ValidationError('Unsupported content language.')
        return value

    def validate_timezone(self, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise serializers.ValidationError('Invalid timezone.')
        return value

    def validate(self, attrs):
        max_per_hour = attrs.get('max_per_hour')
        max_per_day = attrs.get('max_per_day')
        if max_per_hour is not None and max_per_hour < 0:
            raise serializers.ValidationError({'max_per_hour': 'Must be zero or greater.'})
        if max_per_day is not None and max_per_day < 0:
            raise serializers.ValidationError({'max_per_day': 'Must be zero or greater.'})
        return attrs


class NotificationPreferenceAdminSerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        from .delivery_limits import effective_delivery_limits
        data = super().to_representation(instance)
        data.update(effective_delivery_limits(instance))
        return data

    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)

    class Meta:
        model = NotificationPreference
        fields = [
            'id',
            'user_id',
            'user_email',
            'enabled',
            'content_language',
            'articles',
            'posters',
            'quotes',
            'ugc',
            'breaking_news',
            'live_news',
            'local_news',
            'sports',
            'politics',
            'entertainment',
            'business',
            'quiet_hours_start',
            'quiet_hours_end',
            'timezone',
            'max_per_hour',
            'max_per_day',
            'snoozed_until',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class UserNotificationAdminSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    notification_id = serializers.UUIDField(source='notification.id', read_only=True)
    notification_title = serializers.CharField(source='notification.title', read_only=True)
    notification_type = serializers.CharField(source='notification.notification_type', read_only=True)
    notification_status = serializers.CharField(source='notification.status', read_only=True)
    deep_link = serializers.CharField(source='notification.deep_link', read_only=True)

    class Meta:
        model = UserNotification
        fields = [
            'id',
            'user_id',
            'user_email',
            'notification_id',
            'notification_title',
            'notification_type',
            'notification_status',
            'deep_link',
            'is_read',
            'read_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class NotificationSubscriptionSerializer(serializers.ModelSerializer):
    target_type = serializers.CharField(read_only=True)
    target_name = serializers.CharField(read_only=True)
    state_name = serializers.CharField(source='state.name_en', read_only=True, allow_null=True)
    district_name = serializers.CharField(source='district.name_en', read_only=True, allow_null=True)
    subdistrict_name = serializers.CharField(source='subdistrict.name_en', read_only=True, allow_null=True)
    village_name = serializers.CharField(source='village.name_en', read_only=True, allow_null=True)
    category_name = serializers.CharField(source='category.name', read_only=True, allow_null=True)
    category_slug = serializers.CharField(source='category.slug', read_only=True, allow_null=True)

    class Meta:
        model = NotificationSubscription
        fields = [
            'id',
            'subscription_type',
            'target_type',
            'target_name',
            'state',
            'state_name',
            'district',
            'district_name',
            'subdistrict',
            'subdistrict_name',
            'village',
            'village_name',
            'category',
            'category_name',
            'category_slug',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class NotificationSubscriptionCreateSerializer(serializers.Serializer):
    subscription_type = serializers.ChoiceField(choices=NotificationSubscription.SubscriptionType.choices)
    state_id = serializers.UUIDField(required=False)
    district_id = serializers.UUIDField(required=False)
    subdistrict_id = serializers.UUIDField(required=False)
    village_id = serializers.UUIDField(required=False)
    category_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        subscription_type = attrs['subscription_type']
        location_keys = ['state_id', 'district_id', 'subdistrict_id', 'village_id']
        supplied_locations = [key for key in location_keys if attrs.get(key)]
        has_category = bool(attrs.get('category_id'))

        if subscription_type == NotificationSubscription.SubscriptionType.LOCATION:
            if len(supplied_locations) != 1:
                raise serializers.ValidationError({'location': 'Provide exactly one of state_id, district_id, subdistrict_id, or village_id.'})
            if has_category:
                raise serializers.ValidationError({'category_id': 'category_id is not valid for location subscriptions.'})
        elif subscription_type == NotificationSubscription.SubscriptionType.CATEGORY:
            if not has_category:
                raise serializers.ValidationError({'category_id': 'category_id is required for category subscriptions.'})
            if supplied_locations:
                raise serializers.ValidationError({'location': 'Location fields are not valid for category subscriptions.'})
        else:
            if supplied_locations or has_category:
                raise serializers.ValidationError({'subscription_type': 'breaking/live subscriptions do not accept target fields.'})
        return attrs

class DeviceTokenUpdateSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    fcm_token = serializers.CharField(max_length=4096)
    installation_secret = serializers.CharField(required=False, write_only=True, max_length=128)

    def validate_fcm_token(self, value):
        if not NotificationService.is_valid_fcm_token(value):
            raise serializers.ValidationError('Invalid FCM token.')
        return value


class NotificationSubscriptionAdminSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    target_type = serializers.CharField(read_only=True)
    target_name = serializers.CharField(read_only=True)
    state_name = serializers.CharField(source='state.name_en', read_only=True, allow_null=True)
    district_name = serializers.CharField(source='district.name_en', read_only=True, allow_null=True)
    subdistrict_name = serializers.CharField(source='subdistrict.name_en', read_only=True, allow_null=True)
    village_name = serializers.CharField(source='village.name_en', read_only=True, allow_null=True)
    category_name = serializers.CharField(source='category.name', read_only=True, allow_null=True)
    category_slug = serializers.CharField(source='category.slug', read_only=True, allow_null=True)
    active_device_count = serializers.SerializerMethodField()
    device_types = serializers.SerializerMethodField()
    last_device_seen_at = serializers.SerializerMethodField()

    class Meta:
        model = NotificationSubscription
        fields = [
            'id',
            'user_id',
            'user_email',
            'subscription_type',
            'target_type',
            'target_name',
            'state',
            'state_name',
            'district',
            'district_name',
            'subdistrict',
            'subdistrict_name',
            'village',
            'village_name',
            'category',
            'category_name',
            'category_slug',
            'is_active',
            'active_device_count',
            'device_types',
            'last_device_seen_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def _active_sessions(self, obj):
        sessions = getattr(obj.user, '_prefetched_objects_cache', {}).get('device_sessions')
        if sessions is None:
            sessions = obj.user.device_sessions.all()
        return [session for session in sessions if session.is_active]

    @extend_schema_field(OpenApiTypes.INT)
    def get_active_device_count(self, obj):
        return len(self._active_sessions(obj))

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_device_types(self, obj):
        return sorted({session.device_type for session in self._active_sessions(obj) if session.device_type})

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_last_device_seen_at(self, obj):
        active_sessions = self._active_sessions(obj)
        if not active_sessions:
            return None
        return max((session.last_used_at for session in active_sessions if session.last_used_at), default=None)

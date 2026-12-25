"""
Auth serializers.
Serializers handle INPUT validation only — no business logic here.
Business logic lives in services.py.
"""
import logging
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from apps.analytics.models import UserPreference
from apps.categories.models import Category
from .models import (
    AccountDeletionRequest,
    AdminUserActionLog,
    DeviceSession,
    PasswordResetAuditLog,
    UserFollowedLocation,
    UserRecentLocation,
)

User = get_user_model()
logger = logging.getLogger(__name__)


# ── Registration ──────────────────────────────────────────────────────────────

class RegisterSerializer(serializers.Serializer):
    installation_secret = serializers.CharField(required=False, write_only=True, max_length=128)
    """
    User registration input.
    We use plain Serializer (not ModelSerializer) for explicit control
    over every field accepted during registration.
    """
    email = serializers.EmailField(max_length=255)
    password = serializers.CharField(
        write_only=True,
        min_length=8,
        style={'input_type': 'password'},
    )
    password_confirm = serializers.CharField(
        write_only=True,
        style={'input_type': 'password'},
    )
    full_name = serializers.CharField(max_length=150)
    preferred_language = serializers.ChoiceField(
        choices=User.LanguageChoice.choices,
        default=User.LanguageChoice.ENGLISH,
        required=False,
    )
    # Device info collected at registration
    device_id = serializers.CharField(max_length=255)
    device_name = serializers.CharField(max_length=200, required=False, default='')
    device_type = serializers.ChoiceField(
        choices=DeviceSession.DeviceType.choices,
        default=DeviceSession.DeviceType.UNKNOWN,
        required=False,
    )
    fcm_token = serializers.CharField(required=False, default='', allow_blank=True)

    def validate_email(self, value):
        email = value.lower().strip()
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError('An account with this email already exists.')
        return email

    def validate_password(self, value):
        # Run Django's built-in password validators
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs['password'] != attrs.pop('password_confirm'):
            raise serializers.ValidationError({'password_confirm': 'Passwords do not match.'})
        return attrs


# ── Login ─────────────────────────────────────────────────────────────────────

class LoginSerializer(serializers.Serializer):
    installation_secret = serializers.CharField(required=False, write_only=True, max_length=128)
    """
    Login input. Validates credentials and device info.
    """
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})
    device_id = serializers.CharField(max_length=255)
    device_name = serializers.CharField(max_length=200, required=False, default='')
    device_type = serializers.ChoiceField(
        choices=DeviceSession.DeviceType.choices,
        default=DeviceSession.DeviceType.UNKNOWN,
        required=False,
    )
    fcm_token = serializers.CharField(required=False, default='', allow_blank=True)

    def validate_email(self, value):
        return value.lower().strip()


# ── Token Refresh ─────────────────────────────────────────────────────────────

class TokenRefreshSerializer(serializers.Serializer):
    """
    Refresh token input. We validate the JTI against DeviceSession
    in the service layer — not just SimpleJWT's blacklist.
    """
    refresh = serializers.CharField()
    device_id = serializers.CharField(max_length=255)


# ── Logout ────────────────────────────────────────────────────────────────────

class LogoutSerializer(serializers.Serializer):
    """
    Logout from a specific device or all devices.
    """
    refresh = serializers.CharField()
    logout_all_devices = serializers.BooleanField(default=False)


# ── Password Change ───────────────────────────────────────────────────────────

class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)
    new_password_confirm = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs.pop('new_password_confirm'):
            raise serializers.ValidationError({'new_password_confirm': 'Passwords do not match.'})
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.lower().strip()


class PasswordResetVerifySerializer(serializers.Serializer):
    email = serializers.EmailField()
    token = serializers.CharField(min_length=20, max_length=255)

    def validate_email(self, value):
        return value.lower().strip()


class PasswordResetConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    token = serializers.CharField(min_length=20, max_length=255)
    new_password = serializers.CharField(write_only=True, min_length=8)
    new_password_confirm = serializers.CharField(write_only=True)

    def validate_email(self, value):
        return value.lower().strip()

    def validate_new_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs.pop('new_password_confirm'):
            raise serializers.ValidationError({'new_password_confirm': 'Passwords do not match.'})
        return attrs


# ── User Profile ──────────────────────────────────────────────────────────────

class UserProfileSerializer(serializers.ModelSerializer):
    """Read + partial update of user profile."""
    verified_mobile = serializers.SerializerMethodField()
    mobile_verified = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'full_name', 'profile_image',
            'preferred_language', 'theme', 'font_size',
            'is_contributor', 'is_admin', 'admin_modules', 'created_at',
            'verified_mobile', 'mobile_verified',
        ]
        read_only_fields = [
            'id', 'email', 'is_contributor', 'is_admin', 'admin_modules',
            'created_at', 'verified_mobile', 'mobile_verified',
        ]

    def validate_font_size(self, value):
        if not (12 <= value <= 24):
            raise serializers.ValidationError('Font size must be between 12 and 24.')
        return value

    @extend_schema_field(OpenApiTypes.STR)
    def get_verified_mobile(self, obj):
        profile = getattr(obj, 'ugc_profile', None)
        if profile and profile.mobile_verified_at and profile.verified_mobile:
            return profile.verified_mobile
        return None

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_mobile_verified(self, obj):
        profile = getattr(obj, 'ugc_profile', None)
        return bool(profile and profile.mobile_verified_at and profile.verified_mobile)




class AdminUserUpdateSerializer(serializers.ModelSerializer):
    canonical_state = serializers.UUIDField(required=False, allow_null=True)
    canonical_district = serializers.UUIDField(required=False, allow_null=True)
    canonical_subdistrict = serializers.UUIDField(required=False, allow_null=True)
    canonical_village = serializers.UUIDField(required=False, allow_null=True)
    admin_modules = serializers.ListField(
        child=serializers.ChoiceField(choices=User.AdminModule.choices),
        required=False,
        allow_empty=True,
    )

    class Meta:
        model = User
        fields = [
            'full_name',
            'preferred_language',
            'theme',
            'font_size',
            'is_active',
            'is_contributor',
            'is_admin',
            'is_staff',
            'admin_modules',
            'location_state',
            'location_district',
            'location_village',
            'location_subdistrict',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
        ]

    def validate_font_size(self, value):
        if not (12 <= value <= 24):
            raise serializers.ValidationError('Font size must be between 12 and 24.')
        return value

    @transaction.atomic
    def update(self, instance, validated_data):
        canonical_keys = {'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village'}
        canonical_payload = {key: validated_data.pop(key) for key in list(validated_data.keys()) if key in canonical_keys}
        from apps.accounts.location_profile_service import (
            apply_home_location, canonical_payload_from_ids, location_text_updates,
        )

        payload = canonical_payload_from_ids(canonical_payload) if canonical_payload else None
        text_data = {key.removeprefix('location_'): value for key, value in validated_data.items()
                     if key.startswith('location_')}
        validated_data.update(location_text_updates(vars(instance), text_data))
        for field, value in validated_data.items():
            setattr(instance, field, value)
        update_fields = list(validated_data.keys()) + ['updated_at'] if validated_data else []
        if update_fields:
            instance.save(update_fields=update_fields)
        if canonical_payload:
            apply_home_location(instance, payload, source='admin_api')
        return instance


class AdminUserCreateSerializer(serializers.Serializer):
    ROLE_USER = 'user'
    ROLE_CONTRIBUTOR = 'contributor'
    ROLE_CONTENT_STAFF = 'content_staff'
    ROLE_ADMIN = 'admin'

    email = serializers.EmailField(max_length=255)
    full_name = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, validators=[validate_password])
    role = serializers.ChoiceField(
        choices=[ROLE_USER, ROLE_CONTRIBUTOR, ROLE_CONTENT_STAFF, ROLE_ADMIN],
        default=ROLE_USER,
    )
    admin_modules = serializers.ListField(
        child=serializers.ChoiceField(choices=User.AdminModule.choices),
        required=False,
        allow_empty=False,
    )
    status = serializers.ChoiceField(choices=['active', 'inactive'], default='active')
    preferred_language = serializers.ChoiceField(choices=User.LanguageChoice.choices, required=False)

    def validate_email(self, value):
        email = User.objects.normalize_email(value).lower()
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError('A user with this email already exists.')
        return email

    def validate(self, attrs):
        role = attrs.get('role', self.ROLE_USER)
        modules = attrs.get('admin_modules')
        if role == self.ROLE_CONTENT_STAFF:
            attrs['admin_modules'] = modules or list(User.AdminModule.values)
        elif modules:
            raise serializers.ValidationError({
                'admin_modules': 'Admin modules can only be assigned to the content_staff role.'
            })
        else:
            attrs['admin_modules'] = []
        return attrs

    def create(self, validated_data):
        role = validated_data.pop('role')
        account_status = validated_data.pop('status')
        validated_data.update(
            is_active=account_status == 'active',
            is_contributor=role in {self.ROLE_CONTRIBUTOR, self.ROLE_ADMIN},
            is_admin=role == self.ROLE_ADMIN,
            is_staff=role == self.ROLE_ADMIN,
        )
        return User.objects.create_user(**validated_data)


class AdminUserActionRequestSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, max_length=2000, default='')


class AdminUserActionLogSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    performed_by_id = serializers.UUIDField(source='performed_by.id', read_only=True, allow_null=True)
    performed_by_email = serializers.EmailField(source='performed_by.email', read_only=True, allow_null=True)

    class Meta:
        model = AdminUserActionLog
        fields = [
            'id', 'user_id', 'user_email', 'performed_by_id', 'performed_by_email',
            'action', 'notes', 'metadata', 'created_at',
        ]
        read_only_fields = fields

class AdminUserSerializer(serializers.ModelSerializer):
    active_session_count = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'email',
            'full_name',
            'preferred_language',
            'theme',
            'font_size',
            'is_active',
            'is_contributor',
            'is_admin',
            'is_staff',
            'admin_modules',
            'location_state',
            'location_district',
            'location_village',
            'location_subdistrict',
            'location_updated_at',
            'active_session_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.INT)
    def get_active_session_count(self, obj):
        return getattr(obj, 'active_session_count', None) or obj.device_sessions.filter(is_active=True).count()


# ── Device Session ────────────────────────────────────────────────────────────

class DeviceSessionSerializer(serializers.ModelSerializer):
    """Read-only view of active device sessions (security dashboard)."""

    class Meta:
        model = DeviceSession
        fields = [
            'id', 'device_name', 'device_type',
            'last_used_at', 'ip_address', 'is_active', 'created_at',
        ]
        read_only_fields = fields


class AdminDeviceSessionSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    has_fcm_token = serializers.SerializerMethodField()

    class Meta:
        model = DeviceSession
        fields = [
            'id',
            'user_id',
            'user_email',
            'device_id',
            'device_name',
            'device_type',
            'has_fcm_token',
            'last_used_at',
            'ip_address',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_has_fcm_token(self, obj):
        return bool(obj.fcm_token)


class PasswordResetAuditLogAdminSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True, allow_null=True)
    user_email = serializers.EmailField(source='user.email', read_only=True, allow_null=True)

    class Meta:
        model = PasswordResetAuditLog
        fields = [
            'id',
            'user_id',
            'user_email',
            'email',
            'action',
            'ip_address',
            'user_agent',
            'metadata',
            'created_at',
        ]
        read_only_fields = fields


class AdminUserFollowedLocationSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    location_type = serializers.CharField(read_only=True)
    location_name = serializers.CharField(read_only=True)

    class Meta:
        model = UserFollowedLocation
        fields = [
            'id',
            'user_id',
            'user_email',
            'label',
            'location_type',
            'location_name',
            'state',
            'district',
            'subdistrict',
            'village',
            'is_active',
            'last_used_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class AdminUserRecentLocationSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    location_type = serializers.CharField(read_only=True)
    location_name = serializers.CharField(read_only=True)

    class Meta:
        model = UserRecentLocation
        fields = [
            'id',
            'user_id',
            'user_email',
            'location_type',
            'location_name',
            'state',
            'district',
            'subdistrict',
            'village',
            'used_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


# ── Auth Response ─────────────────────────────────────────────────────────────

class AuthResponseSerializer(serializers.Serializer):
    """
    Shape of successful auth response.
    Used for documentation purposes and response construction in service layer.
    """
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserProfileSerializer()
    session_id = serializers.UUIDField()


class UserPreferenceUpdateSerializer(serializers.Serializer):
    category_weights = serializers.DictField(
        child=serializers.FloatField(min_value=0.0, max_value=1.0),
        allow_empty=False,
    )

    def validate_category_weights(self, value):
        valid_slugs = set(Category.objects.filter(is_active=True).values_list('slug', flat=True))
        invalid_keys = [key for key in value.keys() if key not in valid_slugs]
        if invalid_keys:
            raise serializers.ValidationError(
                f'Invalid category keys: {", ".join(sorted(invalid_keys))}'
            )
        return value


class UserPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserPreference
        fields = ['user', 'category_weights', 'top_categories', 'updated_at']
        read_only_fields = ['user', 'updated_at']


class UserLocationSerializer(serializers.Serializer):
    """Accepts lightweight location updates from client."""
    lat = serializers.FloatField(required=False, allow_null=True)
    lon = serializers.FloatField(required=False, allow_null=True)
    city = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    state = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    country = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        # Normalize empty strings to None for DB consistency
        for k in ('city', 'state', 'country'):
            if k in attrs and attrs.get(k) == '':
                attrs[k] = None
        return attrs


class CanonicalLocationInputSerializer(serializers.Serializer):
    state_id = serializers.UUIDField(required=False, allow_null=True)
    district_id = serializers.UUIDField(required=False, allow_null=True)
    subdistrict_id = serializers.UUIDField(required=False, allow_null=True)
    village_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        if not any(attrs.get(key) for key in ('state_id', 'district_id', 'subdistrict_id', 'village_id')):
            raise serializers.ValidationError('At least one canonical location id is required.')
        return attrs


class CanonicalLocationProfileSerializer(serializers.Serializer):
    location_type = serializers.CharField(allow_blank=True)
    location_id = serializers.UUIDField(allow_null=True)
    state = serializers.DictField(allow_null=True)
    district = serializers.DictField(allow_null=True)
    subdistrict = serializers.DictField(allow_null=True)
    village = serializers.DictField(allow_null=True)
    legacy = serializers.DictField()
    location_updated_at = serializers.DateTimeField(allow_null=True)


class FollowLocationInputSerializer(CanonicalLocationInputSerializer):
    label = serializers.ChoiceField(choices=UserFollowedLocation.Label.choices, required=False, default=UserFollowedLocation.Label.FAVORITE)


class UserFollowedLocationSerializer(serializers.ModelSerializer):
    location_type = serializers.CharField(read_only=True)
    location_name = serializers.CharField(read_only=True)
    state_name = serializers.SerializerMethodField()
    district_name = serializers.SerializerMethodField()
    subdistrict_name = serializers.SerializerMethodField()
    village_name = serializers.SerializerMethodField()

    class Meta:
        model = UserFollowedLocation
        fields = [
            'id',
            'label',
            'location_type',
            'location_name',
            'state',
            'district',
            'subdistrict',
            'village',
            'state_name',
            'district_name',
            'subdistrict_name',
            'village_name',
            'is_active',
            'last_used_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def _payload(self, obj):
        village = obj.village
        subdistrict = obj.subdistrict or getattr(village, 'subdistrict', None)
        district = obj.district or getattr(subdistrict, 'district', None)
        state = obj.state or getattr(district, 'state', None)
        return state, district, subdistrict, village

    @extend_schema_field(OpenApiTypes.STR)
    def get_state_name(self, obj):
        state, _district, _subdistrict, _village = self._payload(obj)
        return getattr(state, 'name_en', '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_district_name(self, obj):
        _state, district, _subdistrict, _village = self._payload(obj)
        return getattr(district, 'name_en', '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_subdistrict_name(self, obj):
        _state, _district, subdistrict, _village = self._payload(obj)
        return getattr(subdistrict, 'name_en', '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_village_name(self, obj):
        _state, _district, _subdistrict, village = self._payload(obj)
        return getattr(village, 'name_en', '')


class UserRecentLocationSerializer(serializers.ModelSerializer):
    location_type = serializers.CharField(read_only=True)
    location_name = serializers.CharField(read_only=True)
    state_name = serializers.SerializerMethodField()
    district_name = serializers.SerializerMethodField()
    subdistrict_name = serializers.SerializerMethodField()
    village_name = serializers.SerializerMethodField()

    class Meta:
        model = UserRecentLocation
        fields = [
            'id',
            'location_type',
            'location_name',
            'state',
            'district',
            'subdistrict',
            'village',
            'state_name',
            'district_name',
            'subdistrict_name',
            'village_name',
            'used_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def _payload(self, obj):
        village = obj.village
        subdistrict = obj.subdistrict or getattr(village, 'subdistrict', None)
        district = obj.district or getattr(subdistrict, 'district', None)
        state = obj.state or getattr(district, 'state', None)
        return state, district, subdistrict, village

    @extend_schema_field(OpenApiTypes.STR)
    def get_state_name(self, obj):
        state, _district, _subdistrict, _village = self._payload(obj)
        return getattr(state, 'name_en', '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_district_name(self, obj):
        _state, district, _subdistrict, _village = self._payload(obj)
        return getattr(district, 'name_en', '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_subdistrict_name(self, obj):
        _state, _district, subdistrict, _village = self._payload(obj)
        return getattr(subdistrict, 'name_en', '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_village_name(self, obj):
        _state, _district, _subdistrict, village = self._payload(obj)
        return getattr(village, 'name_en', '')



# ── Account Deletion ──────────────────────────────────────────────────────────

class AccountDeletionRequestCreateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(
        choices=AccountDeletionRequest.Reason.choices,
        default=AccountDeletionRequest.Reason.OTHER,
    )
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    confirm = serializers.BooleanField(
        help_text='Must be true. Guards against accidental submission from the app.',
    )

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError('You must confirm that you want your account deleted.')
        return value


class AccountDeletionRequestSerializer(serializers.ModelSerializer):
    """User-facing view of their own request."""

    class Meta:
        model = AccountDeletionRequest
        fields = [
            'id',
            'status',
            'reason',
            'notes',
            'created_at',
            'reviewed_at',
            'executed_at',
        ]
        read_only_fields = fields


class AdminAccountDeletionRequestSerializer(serializers.ModelSerializer):
    """Admin queue/detail view, including what the account still holds."""

    user_id = serializers.CharField(source='user_identifier', read_only=True)
    reviewed_by_email = serializers.SerializerMethodField()
    account_active = serializers.SerializerMethodField()
    pending_payout_count = serializers.SerializerMethodField()
    available_coins = serializers.SerializerMethodField()
    ugc_submission_count = serializers.SerializerMethodField()

    class Meta:
        model = AccountDeletionRequest
        fields = [
            'id',
            'user_id',
            'user_email',
            'user_full_name',
            'status',
            'reason',
            'notes',
            'admin_notes',
            'requested_ip',
            'reviewed_by_email',
            'reviewed_at',
            'executed_at',
            'purge_summary',
            'account_active',
            'pending_payout_count',
            'available_coins',
            'ugc_submission_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_reviewed_by_email(self, obj):
        return obj.reviewed_by.email if obj.reviewed_by else ''

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_account_active(self, obj):
        return bool(obj.user and obj.user.is_active)

    @extend_schema_field(OpenApiTypes.INT)
    def get_pending_payout_count(self, obj):
        if not obj.user:
            return 0
        from apps.rewards.models import RewardPayoutRequest
        return RewardPayoutRequest.objects.filter(
            user=obj.user, status=RewardPayoutRequest.Status.PENDING
        ).count()

    @extend_schema_field(OpenApiTypes.INT)
    def get_available_coins(self, obj):
        if not obj.user:
            return 0
        from apps.rewards.models import RewardWallet
        wallet = RewardWallet.objects.filter(user=obj.user).first()
        return wallet.available_coins if wallet else 0

    @extend_schema_field(OpenApiTypes.INT)
    def get_ugc_submission_count(self, obj):
        if not obj.user:
            return 0
        from apps.ugc.models import UserNewsSubmission
        return UserNewsSubmission.objects.filter(user=obj.user).count()


class AdminAccountDeletionReviewSerializer(serializers.Serializer):
    admin_notes = serializers.CharField(required=False, allow_blank=True, max_length=1000)

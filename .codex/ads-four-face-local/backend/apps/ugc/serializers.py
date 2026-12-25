from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field

from apps.locations.services.location_reference_service import LocationReferenceService
from apps.core.top_stories import TopStorySerializerMixin
from apps.ugc.models import (
    ModerationLog,
    OTPDelivery,
    SubmissionReport,
    UGCReaction,
    UGCUserProfile,
    UserNewsSubmission,
    UserNewsSubmissionMedia,
)
from apps.ugc.identity import public_uploader_avatar_url, public_uploader_display_name
from apps.ugc.validators.mobile_validator import INDIAN_MOBILE_ERROR, validate_indian_mobile

UGC_PUBLICATION_LEVELS = ('local', 'district', 'state', 'global')
UGC_PUBLICATION_LEVEL_KEY = 'publication_level'


class IndianMobileField(serializers.CharField):
    default_error_messages = {
        'invalid': INDIAN_MOBILE_ERROR,
        'blank': INDIAN_MOBILE_ERROR,
        'required': INDIAN_MOBILE_ERROR,
    }

    def __init__(self, **kwargs):
        kwargs.setdefault('trim_whitespace', False)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            return validate_indian_mobile(value)
        except Exception:
            self.fail('invalid')


class SendOTPSerializer(serializers.Serializer):
    mobile = IndianMobileField()


class VerifyOTPSerializer(serializers.Serializer):
    mobile = IndianMobileField()
    otp = serializers.RegexField(regex=r'^\d{6}$', max_length=6)


class FirebasePhoneVerificationSerializer(serializers.Serializer):
    id_token = serializers.CharField(write_only=True, max_length=8192)


class UGCSubmissionMediaInputSerializer(serializers.Serializer):
    media_type = serializers.ChoiceField(choices=UserNewsSubmission.MediaType.choices)
    media_url = serializers.URLField(max_length=1000)
    thumbnail_url = serializers.URLField(required=False, allow_blank=True, max_length=1000)
    sort_order = serializers.IntegerField(required=False, min_value=0)
    is_primary = serializers.BooleanField(required=False, default=False)


class UserNewsSubmissionCreateSerializer(serializers.Serializer):
    mobile = IndianMobileField()
    title = serializers.CharField(max_length=255)
    description = serializers.CharField()
    category = serializers.CharField(max_length=100, required=False, allow_blank=True)
    language = serializers.RegexField(regex=r'^[a-z]{2,10}$', max_length=10, required=False)
    content_type = serializers.ChoiceField(choices=UserNewsSubmission.ContentType.choices)
    media_url = serializers.URLField(required=False, allow_blank=True, max_length=1000)
    thumbnail_url = serializers.URLField(required=False, allow_blank=True, max_length=1000)
    media_items = UGCSubmissionMediaInputSerializer(many=True, required=False)
    location_lat = serializers.DecimalField(max_digits=9, decimal_places=6)
    location_lon = serializers.DecimalField(max_digits=9, decimal_places=6)
    village = serializers.CharField(max_length=150, required=False, allow_blank=True)
    subdistrict = serializers.CharField(max_length=150, required=False, allow_blank=True)
    district = serializers.CharField(max_length=150, required=False, allow_blank=True)
    state = serializers.CharField(max_length=150, required=False, allow_blank=True)
    country = serializers.CharField(max_length=150, required=False, allow_blank=True)


class MediaUploadSerializer(serializers.Serializer):
    submission_id = serializers.UUIDField()
    mobile = IndianMobileField()
    media_type = serializers.ChoiceField(choices=UserNewsSubmission.MediaType.choices)
    media_types = serializers.CharField(required=False, allow_blank=True)
    file = serializers.FileField(required=False)

    def validate(self, attrs):
        request = self.context.get('request')
        has_file = bool(attrs.get('file'))
        has_files = bool(request and request.FILES.getlist('files'))
        if not has_file and not has_files:
            raise serializers.ValidationError({'file': 'Provide file or files.'})
        return attrs


class UGCSubmissionMediaSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserNewsSubmissionMedia
        fields = [
            'id',
            'media_type',
            'media_url',
            'thumbnail_url',
            'sort_order',
            'is_primary',
            'upload_status',
            'validation_status',
            'created_at',
        ]
        read_only_fields = fields


class AdminMediaReplaceSerializer(serializers.Serializer):
    file = serializers.FileField()
    thumbnail = serializers.FileField(required=False)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=2000)


class BrandedMediaUploadSerializer(AdminMediaReplaceSerializer):
    pass


class SubmissionReportCreateSerializer(serializers.Serializer):
    submission_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=100)
    notes = serializers.CharField(required=False, allow_blank=True)


class SubmissionReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubmissionReport
        fields = ['id', 'submission', 'reason', 'notes', 'status', 'created_at']
        read_only_fields = fields


class OTPDeliveryAdminSerializer(serializers.ModelSerializer):
    otp_id = serializers.UUIDField(source='otp.id', read_only=True)

    class Meta:
        model = OTPDelivery
        fields = [
            'id',
            'otp_id',
            'mobile',
            'provider',
            'provider_message_id',
            'status',
            'attempt_count',
            'failure_reason',
            'sent_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class UGCFeedItemSerializer(serializers.ModelSerializer):
    type = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    district = serializers.SerializerMethodField()
    subdistrict = serializers.SerializerMethodField()
    village = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()
    trust_level = serializers.SerializerMethodField()
    trust_score = serializers.SerializerMethodField()
    priority_score = serializers.SerializerMethodField()
    uploader = serializers.SerializerMethodField()
    media_items = serializers.SerializerMethodField()
    my_reaction = serializers.SerializerMethodField()
    is_liked_by_user = serializers.SerializerMethodField()
    is_disliked_by_user = serializers.SerializerMethodField()
    is_bookmarked = serializers.SerializerMethodField()

    class Meta:
        model = UserNewsSubmission
        fields = [
            'id',
            'type',
            'title',
            'description',
            'language',
            'thumbnail_url',
            'media_url',
            'media_type',
            'media_items',
            'district',
            'state',
            'village',
            'subdistrict',
            'created_at',
            'published_at',
            'priority_score',
            'source',
            'trust_level',
            'trust_score',
            'uploader',
            'like_count',
            'dislike_count',
            'my_reaction',
            'is_liked_by_user',
            'is_disliked_by_user',
            'is_bookmarked',
        ]

    @extend_schema_field(OpenApiTypes.STR)
    def get_type(self, obj):
        return 'ugc'


    @extend_schema_field(OpenApiTypes.STR)
    def get_state(self, obj):
        return obj.state or self._location_text(obj)[0]

    @extend_schema_field(OpenApiTypes.STR)
    def get_district(self, obj):
        return obj.district or self._location_text(obj)[1]

    @extend_schema_field(OpenApiTypes.STR)
    def get_subdistrict(self, obj):
        return obj.subdistrict or self._location_text(obj)[2]

    @extend_schema_field(OpenApiTypes.STR)
    def get_village(self, obj):
        return obj.village or self._location_text(obj)[3]

    @staticmethod
    def _location_text(obj):
        village = getattr(obj, 'canonical_village', None)
        subdistrict = getattr(obj, 'canonical_subdistrict', None) or getattr(village, 'subdistrict', None)
        district = getattr(obj, 'canonical_district', None) or getattr(subdistrict, 'district', None)
        state = getattr(obj, 'canonical_state', None) or getattr(district, 'state', None)
        return (
            getattr(state, 'name_en', '') or '',
            getattr(district, 'name_en', '') or '',
            getattr(subdistrict, 'name_en', '') or '',
            getattr(village, 'name_en', '') or '',
        )

    @extend_schema_field(OpenApiTypes.STR)
    def get_source(self, obj):
        return obj.source_type

    @extend_schema_field(OpenApiTypes.STR)
    def get_trust_level(self, obj):
        profile = getattr(obj.user, 'ugc_profile', None)
        return getattr(profile, 'reporter_level', 'NEW_USER')

    @extend_schema_field(OpenApiTypes.INT)
    def get_trust_score(self, obj):
        profile = getattr(obj.user, 'ugc_profile', None)
        return getattr(profile, 'trust_score', 0)

    @extend_schema_field(OpenApiTypes.INT)
    def get_priority_score(self, obj):
        return int(getattr(obj, 'priority_score', 0) or 0)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_uploader(self, obj):
        profile = getattr(obj.user, 'ugc_profile', None)
        return {
            'id': str(obj.user_id),
            'display_name': public_uploader_display_name(obj.user),
            'trust_level': getattr(profile, 'reporter_level', 'NEW_USER'),
            'avatar_url': public_uploader_avatar_url(obj.user),
        }

    @extend_schema_field(OpenApiTypes.STR)
    def get_my_reaction(self, obj):
        return getattr(obj, 'my_reaction', None)

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_is_liked_by_user(self, obj):
        return getattr(obj, 'my_reaction', None) == UGCReaction.ReactionType.LIKE

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_is_disliked_by_user(self, obj):
        return getattr(obj, 'my_reaction', None) == UGCReaction.ReactionType.DISLIKE

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_is_bookmarked(self, obj):
        return bool(getattr(obj, 'is_bookmarked', False))

    @extend_schema_field(UGCSubmissionMediaSerializer(many=True))
    def get_media_items(self, obj):
        media_items = list(getattr(obj, '_prefetched_objects_cache', {}).get('media_items', []))
        if not media_items and hasattr(obj, 'media_items'):
            media_items = list(obj.media_items.order_by('sort_order', 'created_at', 'id'))
        if media_items:
            return UGCSubmissionMediaSerializer(media_items, many=True).data
        if obj.media_url:
            return [{
                'id': str(obj.id),
                'media_type': obj.media_type,
                'media_url': obj.media_url,
                'thumbnail_url': obj.thumbnail_url,
                'sort_order': 0,
                'is_primary': True,
                'upload_status': obj.upload_status,
                'validation_status': obj.validation_status,
                'created_at': obj.created_at,
            }]
        return []


class ModerationQueueItemSerializer(serializers.ModelSerializer):
    report_count = serializers.IntegerField(read_only=True)
    trust_level = serializers.SerializerMethodField()
    blocked_uploader = serializers.SerializerMethodField()

    class Meta:
        model = UserNewsSubmission
        fields = [
            'id',
            'user',
            'title',
            'language',
            'mobile',
            'status',
            'district',
            'state',
            'duplicate_flagged',
            'duplicate_score',
            'report_count',
            'trust_level',
            'blocked_uploader',
            'created_at',
        ]

    @extend_schema_field(OpenApiTypes.STR)
    def get_trust_level(self, obj):
        profile = getattr(obj.user, 'ugc_profile', None)
        return getattr(profile, 'reporter_level', 'NEW_USER')

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_blocked_uploader(self, obj):
        profile = getattr(obj.user, 'ugc_profile', None)
        return bool(getattr(profile, 'is_blocked_uploader', False))


class UserNewsSubmissionSerializer(serializers.ModelSerializer):
    media_items = serializers.SerializerMethodField()

    class Meta:
        model = UserNewsSubmission
        fields = [
            'id',
            'title',
            'description',
            'category',
            'language',
            'content_type',
            'media_url',
            'thumbnail_url',
            'media_type',
            'media_items',
            'media_metadata',
            'upload_status',
            'validation_status',
            'duplicate_score',
            'duplicate_matches',
            'duplicate_flagged',
            'like_count',
            'dislike_count',
            'location_lat',
            'location_lon',
            'village',
            'subdistrict',
            'district',
            'state',
            'country',
            'status',
            'source_type',
            'mobile_verified',
            'created_at',
            'published_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(UGCSubmissionMediaSerializer(many=True))
    def get_media_items(self, obj):
        return UGCFeedItemSerializer().get_media_items(obj)


class ReporterSubmissionStatusSerializer(serializers.ModelSerializer):
    reporter_status = serializers.SerializerMethodField()
    status_label = serializers.SerializerMethodField()
    upload_status_label = serializers.SerializerMethodField()
    validation_status_label = serializers.SerializerMethodField()
    review_note = serializers.SerializerMethodField()
    next_action = serializers.SerializerMethodField()
    can_upload_media = serializers.SerializerMethodField()
    can_resubmit = serializers.SerializerMethodField()
    media_items = serializers.SerializerMethodField()
    moderation_timeline = serializers.SerializerMethodField()

    class Meta:
        model = UserNewsSubmission
        fields = [
            'id',
            'title',
            'description',
            'category',
            'language',
            'content_type',
            'media_url',
            'thumbnail_url',
            'media_type',
            'media_items',
            'upload_status',
            'upload_status_label',
            'validation_status',
            'validation_status_label',
            'status',
            'status_label',
            'reporter_status',
            'review_note',
            'next_action',
            'can_upload_media',
            'can_resubmit',
            'mobile_verified',
            'duplicate_flagged',
            'duplicate_score',
            'location_lat',
            'location_lon',
            'village',
            'subdistrict',
            'district',
            'state',
            'country',
            'created_at',
            'published_at',
            'updated_at',
            'moderation_timeline',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_status(self, obj):
        if obj.status in {
            UserNewsSubmission.Status.PENDING,
            UserNewsSubmission.Status.PENDING_REVIEW,
            UserNewsSubmission.Status.UNDER_REVIEW,
            UserNewsSubmission.Status.FLAGGED,
        }:
            return 'pending'
        if obj.status == UserNewsSubmission.Status.APPROVED:
            return 'published'
        if obj.status == UserNewsSubmission.Status.REJECTED:
            return 'rejected'
        return obj.status.lower()

    @extend_schema_field(OpenApiTypes.STR)
    def get_status_label(self, obj):
        return obj.get_status_display()

    @extend_schema_field(OpenApiTypes.STR)
    def get_upload_status_label(self, obj):
        return obj.get_upload_status_display()

    @extend_schema_field(OpenApiTypes.STR)
    def get_validation_status_label(self, obj):
        return obj.get_validation_status_display()

    @extend_schema_field(OpenApiTypes.STR)
    def get_review_note(self, obj):
        if obj.status == UserNewsSubmission.Status.REJECTED:
            return obj.admin_notes or ''
        if obj.status == UserNewsSubmission.Status.FLAGGED:
            return 'Your submission needs additional editorial review.'
        return ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_next_action(self, obj):
        if obj.status == UserNewsSubmission.Status.APPROVED:
            return 'view_in_feed'
        if obj.status == UserNewsSubmission.Status.REJECTED:
            return 'create_new_submission'
        if self._has_media_workflow(obj) and obj.upload_status == UserNewsSubmission.UploadStatus.FAILED:
            return 'upload_failed_retry_media'
        if self._has_media_workflow(obj) and obj.upload_status in {
            UserNewsSubmission.UploadStatus.PENDING,
            UserNewsSubmission.UploadStatus.PROCESSING,
        }:
            return 'wait_media_processing'
        if obj.status in {
            UserNewsSubmission.Status.PENDING,
            UserNewsSubmission.Status.PENDING_REVIEW,
            UserNewsSubmission.Status.UNDER_REVIEW,
            UserNewsSubmission.Status.FLAGGED,
        }:
            return 'wait_editor_review'
        return 'none'

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_can_upload_media(self, obj):
        return obj.status in {
            UserNewsSubmission.Status.PENDING,
            UserNewsSubmission.Status.PENDING_REVIEW,
        } and obj.upload_status in {
            UserNewsSubmission.UploadStatus.PENDING,
            UserNewsSubmission.UploadStatus.FAILED,
        }

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_can_resubmit(self, obj):
        return False

    @staticmethod
    def _has_media_workflow(obj):
        return obj.content_type in {
            UserNewsSubmission.ContentType.IMAGE,
            UserNewsSubmission.ContentType.VIDEO,
        } or bool(obj.media_url or obj.media_type)

    @extend_schema_field(UGCSubmissionMediaSerializer(many=True))
    def get_media_items(self, obj):
        return UGCFeedItemSerializer().get_media_items(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_moderation_timeline(self, obj):
        logs = list(getattr(obj, '_prefetched_objects_cache', {}).get('moderation_logs', []))
        if not logs and hasattr(obj, 'moderation_logs'):
            logs = list(obj.moderation_logs.order_by('created_at', 'id'))
        return [
            {
                'action': log.action,
                'old_status': log.old_status,
                'new_status': log.new_status,
                'created_at': log.created_at,
            }
            for log in logs
        ]


class UserNewsSubmissionAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.SerializerMethodField()
    report_count = serializers.IntegerField(read_only=True)
    publication_level = serializers.SerializerMethodField()
    media_items = serializers.SerializerMethodField()

    class Meta:
        model = UserNewsSubmission
        fields = [
            'id',
            'user',
            'user_email',
            'is_top_story', 'top_story_priority', 'top_story_expires_at',
            'mobile',
            'title',
            'description',
            'category',
            'language',
            'content_type',
            'media_url',
            'thumbnail_url',
            'media_type',
            'media_items',
            'media_metadata',
            'original_media_url',
            'branded_media_url',
            'branded_media_metadata',
            'branded_at',
            'branded_by',
            'upload_status',
            'validation_status',
            'duplicate_score',
            'duplicate_matches',
            'duplicate_flagged',
            'location_lat',
            'location_lon',
            'village',
            'subdistrict',
            'district',
            'state',
            'country',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
            'status',
            'source_type',
            'admin_notes',
            'mobile_verified',
            'report_count',
            'publication_level',
            'created_at',
            'published_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_user_email(self, obj):
        return obj.user.email if obj.user else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_publication_level(self, obj):
        metadata = getattr(obj, 'media_metadata', None) or {}
        return metadata.get(UGC_PUBLICATION_LEVEL_KEY) or 'local'

    @extend_schema_field(UGCSubmissionMediaSerializer(many=True))
    def get_media_items(self, obj):
        return UGCFeedItemSerializer().get_media_items(obj)



class ModerationLogAdminSerializer(serializers.ModelSerializer):
    submission_title = serializers.SerializerMethodField()
    admin_email = serializers.SerializerMethodField()

    class Meta:
        model = ModerationLog
        fields = [
            'id',
            'submission',
            'submission_title',
            'admin_user',
            'admin_email',
            'action',
            'old_status',
            'new_status',
            'notes',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_submission_title(self, obj):
        return obj.submission.title if obj.submission else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_admin_email(self, obj):
        return obj.admin_user.email if obj.admin_user else ''


class UGCUserProfileAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.SerializerMethodField()
    submission_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = UGCUserProfile
        fields = [
            'id',
            'user',
            'user_email',
            'mobile_verified_at',
            'verified_mobile',
            'trust_score',
            'reporter_level',
            'is_blocked_uploader',
            'daily_upload_count',
            'last_upload_at',
            'submission_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_user_email(self, obj):
        return obj.user.email if obj.user else ''


class UserNewsSubmissionAdminUpdateSerializer(TopStorySerializerMixin, serializers.ModelSerializer):
    language = serializers.RegexField(regex=r'^[a-z]{2,10}$', max_length=10, required=False)
    publication_level = serializers.ChoiceField(
        choices=[(level, level.title()) for level in UGC_PUBLICATION_LEVELS],
        required=False,
        write_only=True,
    )

    class Meta:
        model = UserNewsSubmission
        fields = [
            'title',
            'is_top_story', 'top_story_priority', 'top_story_expires_at',
            'description',
            'category',
            'language',
            'content_type',
            'media_type',
            'media_url',
            'thumbnail_url',
            'location_lat',
            'location_lon',
            'village',
            'subdistrict',
            'district',
            'state',
            'country',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
            'admin_notes',
            'publication_level',
        ]
        extra_kwargs = {
            'title': {'required': False},
            'description': {'required': False},
            'content_type': {'required': False},
            'media_type': {'required': False, 'allow_blank': True},
            'media_url': {'required': False, 'allow_blank': True},
            'thumbnail_url': {'required': False, 'allow_blank': True},
            'village': {'required': False, 'allow_blank': True},
            'subdistrict': {'required': False, 'allow_blank': True},
            'district': {'required': False, 'allow_blank': True},
            'state': {'required': False, 'allow_blank': True},
            'country': {'required': False, 'allow_blank': True},
            'admin_notes': {'required': False, 'allow_blank': True},
        }

    def validate(self, attrs):
        if any(field in attrs for field in LocationReferenceService.CANONICAL_FIELDS):
            try:
                LocationReferenceService.validate_values(
                    state=attrs.get('canonical_state') if 'canonical_state' in attrs else getattr(self.instance, 'canonical_state', None),
                    district=attrs.get('canonical_district') if 'canonical_district' in attrs else getattr(self.instance, 'canonical_district', None),
                    subdistrict=attrs.get('canonical_subdistrict') if 'canonical_subdistrict' in attrs else getattr(self.instance, 'canonical_subdistrict', None),
                    village=attrs.get('canonical_village') if 'canonical_village' in attrs else getattr(self.instance, 'canonical_village', None),
                )
            except DjangoValidationError as exc:
                raise serializers.ValidationError(exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)
        return attrs

    def update(self, instance, validated_data):
        duplicate_fields = {
            'title', 'description', 'category', 'location_lat', 'location_lon',
            'village', 'subdistrict', 'district', 'state',
            'canonical_state', 'canonical_district', 'canonical_subdistrict',
            'canonical_village',
        }
        should_recalculate_duplicate = bool(duplicate_fields.intersection(validated_data))
        publication_level = validated_data.pop('publication_level', None)
        canonical_present = any(field in validated_data for field in LocationReferenceService.CANONICAL_FIELDS)
        instance = super().update(instance, validated_data)
        if canonical_present:
            canonical = LocationReferenceService.validate_values(
                state=instance.canonical_state,
                district=instance.canonical_district,
                subdistrict=instance.canonical_subdistrict,
                village=instance.canonical_village,
            )
            if canonical.has_value:
                instance.canonical_state = canonical.state if canonical.state and not any([canonical.district, canonical.subdistrict, canonical.village]) else None
                instance.canonical_district = canonical.district if canonical.district and not any([canonical.subdistrict, canonical.village]) else None
                instance.canonical_subdistrict = canonical.subdistrict if canonical.subdistrict and not canonical.village else None
                instance.canonical_village = canonical.village
                instance.state = canonical.state.name_en if canonical.state else ''
                instance.district = canonical.district.name_en if canonical.district else ''
                instance.subdistrict = canonical.subdistrict.name_en if canonical.subdistrict else ''
                instance.village = canonical.village.name_en if canonical.village else ''
        if publication_level:
            metadata = dict(instance.media_metadata or {})
            metadata[UGC_PUBLICATION_LEVEL_KEY] = publication_level
            instance.media_metadata = metadata
        if canonical_present or publication_level:
            instance.save(update_fields=[
                'canonical_state',
                'canonical_district',
                'canonical_subdistrict',
                'canonical_village',
                'state',
                'district',
                'subdistrict',
                'village',
                'media_metadata',
                'updated_at',
            ])
        if should_recalculate_duplicate:
            from apps.ugc.services.duplicate_service import DuplicateService

            DuplicateService.recalculate(instance)
        return instance


class SubmissionReportAdminSerializer(serializers.ModelSerializer):
    submission_title = serializers.SerializerMethodField()
    reporter_email = serializers.SerializerMethodField()
    reporter_display = serializers.SerializerMethodField()

    class Meta:
        model = SubmissionReport
        fields = [
            'id',
            'submission',
            'submission_title',
            'reporter_user',
            'reporter_email',
            'reporter_display',
            'guest_actor_hash',
            'reason',
            'notes',
            'status',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_submission_title(self, obj):
        return obj.submission.title if obj.submission else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_email(self, obj):
        return obj.reporter_user.email if obj.reporter_user else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_display(self, obj):
        if obj.reporter_user:
            return obj.reporter_user.email
        if obj.guest_actor_hash:
            return f'Guest device: {obj.guest_actor_hash[:12]}'
        return ''


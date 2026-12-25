"""
Article serializers.

ArticleFeedSerializer  — lightweight, used in feed lists (NO content field)
ArticleDetailSerializer — full content, used in article detail view
ArticleCreateSerializer — admin/contributor input with full validation
BlogSerializer         — short-form content
LiveNewsSerializer     — YouTube embeds
EPaperSerializer       — PDF edition list
"""
import hashlib
import uuid
from pathlib import Path
from django.conf import settings
from urllib.parse import urlparse
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.storage import default_storage
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import serializers
from apps.categories.serializers import CategorySerializer
from apps.core.top_stories import TopStorySerializerMixin
from apps.core.share_urls import article_share_url, video_share_url
from apps.locations.services.location_reference_service import LocationReferenceService
from apps.articles.services.youtube_validation_service import YouTubeValidationService
from .models import (
    Article,
    ArticleMedia,
    ArticleComment,
    ArticleCommentModerationLog,
    ArticleCommentReport,
    ArticleReport,
    ArticleReaction,
    ArticleWorkflowLog,
    Blog,
    LiveNews,
    EPaper,
    RecommendationStats,
    ReadingHistory,
    TTSCache,
    TTSMetrics,
)
from .models import NewsVideo
from drf_spectacular.utils import extend_schema_field, OpenApiTypes


class AbsoluteThumbnailURLMixin:
    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field_name in ('thumbnail_url', 'video_url'):
            url = data.get(field_name)
            if url:
                data[field_name] = self._absolute_url(url)
        return data

    def _absolute_url(self, url: str) -> str:
        if not url:
            return ''
        parsed = urlparse(url)
        if parsed.scheme and parsed.netloc:
            return url
        request = self.context.get('request')
        if request and url.startswith('/'):
            return request.build_absolute_uri(url)
        return url


class ArticleMediaSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    thumbnail_url = serializers.SerializerMethodField()

    class Meta:
        model = ArticleMedia
        fields = [
            'id',
            'media_type',
            'url',
            'thumbnail_url',
            'caption',
            'sort_order',
            'is_primary',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.URI)
    def get_url(self, obj) -> str:
        url = obj.resolved_url
        return self._absolute_url(url)

    @extend_schema_field(OpenApiTypes.URI)
    def get_thumbnail_url(self, obj) -> str:
        return self._absolute_url(obj.thumbnail_url)

    def _absolute_url(self, url: str) -> str:
        if not url:
            return ''
        parsed = urlparse(url)
        if parsed.scheme and parsed.netloc:
            return url
        request = self.context.get('request')
        if request and url.startswith('/'):
            return request.build_absolute_uri(url)
        return url


class ArticleMediaInputSerializer(serializers.Serializer):
    media_type = serializers.ChoiceField(choices=Article.MediaType.choices)
    url = serializers.URLField(max_length=1000)
    thumbnail_url = serializers.URLField(required=False, allow_blank=True, max_length=1000)
    caption = serializers.CharField(required=False, allow_blank=True, max_length=255)
    sort_order = serializers.IntegerField(required=False, min_value=0)
    is_primary = serializers.BooleanField(required=False, default=False)


class ArticleMediaUploadSerializer(serializers.Serializer):
    media_type = serializers.ChoiceField(choices=Article.MediaType.choices)
    file = serializers.FileField()
    thumbnail_url = serializers.URLField(required=False, allow_blank=True, max_length=1000)
    caption = serializers.CharField(required=False, allow_blank=True, max_length=255)
    sort_order = serializers.IntegerField(required=False, min_value=0)
    is_primary = serializers.BooleanField(required=False, default=False)


class ArticleMediaUpdateSerializer(serializers.Serializer):
    thumbnail_url = serializers.URLField(required=False, allow_blank=True, max_length=1000)
    caption = serializers.CharField(required=False, allow_blank=True, max_length=255)
    sort_order = serializers.IntegerField(required=False, min_value=0)
    is_primary = serializers.BooleanField(required=False)


class ArticleFeedSerializer(AbsoluteThumbnailURLMixin, serializers.ModelSerializer):
    """
    Lightweight serializer for feed cards.
    NEVER includes 'content' — that's expensive to serialize at list scale.
    """
    category = CategorySerializer(read_only=True)
    author_name = serializers.SerializerMethodField()
    is_bookmarked = serializers.SerializerMethodField()
    share_url = serializers.SerializerMethodField()
    village = serializers.SerializerMethodField()
    subdistrict = serializers.SerializerMethodField()
    my_reaction = serializers.SerializerMethodField()
    media_items = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = [
            'id', 'title', 'slug', 'summary',
            'thumbnail_url', 'media_type', 'video_url', 'video_duration_seconds', 'category', 'author_name',
            'media_items',
            'source_name', 'language',
            'is_featured', 'is_breaking',
            'is_bookmarked', 'share_url',
            'read_time_minutes', 'view_count', 'like_count', 'dislike_count', 'comment_count', 'my_reaction',
            'published_at',
            # Location-aware fields
            'state', 'district', 'village', 'subdistrict',
            'is_regional', 'priority_score', 'location_tags', 'coverage_level',
        ]

    def get_author_name(self, obj) -> str:
        if obj.author:
            return obj.author.display_name
        return obj.source_name or 'VARADHI News'

    def get_is_bookmarked(self, obj) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        return bool(getattr(obj, 'is_bookmarked', False))

    @extend_schema_field({'type': 'string', 'nullable': True})
    def get_my_reaction(self, obj) -> str | None:
        return getattr(obj, 'my_reaction', None)

    @extend_schema_field({'type': 'string', 'nullable': True})
    def get_share_url(self, obj) -> str | None:
        return article_share_url(obj.slug)

    def _metadata_location(self, obj, key: str) -> str:
        metadata = getattr(obj, 'metadata', None) or {}
        value = metadata.get(key)
        if value:
            return str(value)
        return ''

    def get_village(self, obj) -> str:
        value = getattr(obj, 'village', None) or self._metadata_location(obj, 'village')
        if value:
            return str(value)
        tags = getattr(obj, 'location_tags', None) or []
        district = (getattr(obj, 'district', '') or '').strip().lower()
        state = (getattr(obj, 'state', '') or '').strip().lower()
        for tag in tags:
            tag_text = str(tag).strip()
            if tag_text and tag_text.lower() not in {district, state}:
                return tag_text
        return ''

    def get_subdistrict(self, obj) -> str:
        return str(getattr(obj, 'subdistrict', None) or self._metadata_location(obj, 'subdistrict'))

    @extend_schema_field(ArticleMediaSerializer(many=True))
    def get_media_items(self, obj):
        prefetched = getattr(obj, '_prefetched_objects_cache', {})
        if 'media_items' in prefetched:
            media_items = list(prefetched['media_items'])
        elif hasattr(obj, 'media_items'):
            media_items = list(obj.media_items.order_by('sort_order', 'created_at', 'id'))
        else:
            media_items = []
        if media_items:
            return ArticleMediaSerializer(media_items, many=True, context=self.context).data
        if obj.media_type == Article.MediaType.VIDEO and obj.video_url:
            return [{
                'id': str(obj.id),
                'media_type': Article.MediaType.VIDEO,
                'url': self._absolute_url(obj.video_url),
                'thumbnail_url': self._absolute_url(obj.thumbnail_url),
                'caption': '',
                'sort_order': 0,
                'is_primary': True,
                'created_at': obj.created_at,
            }]
        if obj.thumbnail_url:
            return [{
                'id': str(obj.id),
                'media_type': Article.MediaType.IMAGE,
                'url': self._absolute_url(obj.thumbnail_url),
                'thumbnail_url': self._absolute_url(obj.thumbnail_url),
                'caption': '',
                'sort_order': 0,
                'is_primary': True,
                'created_at': obj.created_at,
            }]
        return []


class RecommendationSerializer(ArticleFeedSerializer):
    """Same as feed serializer but includes optional `tts_url`."""
    tts_url = serializers.SerializerMethodField()

    class Meta(ArticleFeedSerializer.Meta):
        fields = ArticleFeedSerializer.Meta.fields + ['tts_url']

    @extend_schema_field(OpenApiTypes.URI)
    def get_tts_url(self, obj) -> str:
        tts_by_article_id = self.context.get('tts_by_article_id') or {}
        if obj.id in tts_by_article_id:
            tts = tts_by_article_id[obj.id]
            try:
                return self.context.get('request').build_absolute_uri(tts.file.url) if self.context.get('request') else tts.file.url
            except Exception:
                return ''
        # find latest successful TTS for this article
        from apps.articles.models import TTSCache
        qs = TTSCache.objects.filter(content_type='article', object_id=obj.id, status='success').order_by('-created_at')
        if not qs.exists():
            return ''
        tts = qs.first()
        try:
            return self.context.get('request').build_absolute_uri(tts.file.url) if self.context.get('request') else tts.file.url
        except Exception:
            return ''


class ArticleDetailSerializer(AbsoluteThumbnailURLMixin, serializers.ModelSerializer):
    """Full article with content. Used only on detail endpoint."""
    category = CategorySerializer(read_only=True)
    author_name = serializers.SerializerMethodField()
    is_bookmarked = serializers.SerializerMethodField()
    tts_url = serializers.SerializerMethodField()
    share_url = serializers.SerializerMethodField()
    village = serializers.SerializerMethodField()
    subdistrict = serializers.SerializerMethodField()
    my_reaction = serializers.SerializerMethodField()
    media_items = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = [
            'id', 'title', 'slug', 'summary', 'content',
            'thumbnail_url', 'media_type', 'video_url', 'video_duration_seconds', 'category', 'author_name',
            'media_items',
            'source_url', 'source_name', 'source_logo_url',
            'language', 'is_featured', 'is_breaking',
            'seo_title', 'seo_description', 'seo_tags',
            'read_time_minutes', 'view_count', 'like_count', 'dislike_count', 'comment_count', 'my_reaction',
            'published_at', 'is_bookmarked',
            'share_url', 'village', 'subdistrict',
            'state', 'district', 'coverage_level',
            'tts_url',
        ]

    def get_author_name(self, obj) -> str:
        if obj.author:
            return obj.author.display_name
        return obj.source_name or 'VARADHI News'

    def get_is_bookmarked(self, obj) -> bool:
        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            return False
        # Annotated by selector to avoid N+1
        return getattr(obj, 'is_bookmarked', False)

    @extend_schema_field({'type': 'string', 'nullable': True})
    def get_my_reaction(self, obj) -> str | None:
        return getattr(obj, 'my_reaction', None)

    @extend_schema_field({'type': 'string', 'nullable': True})
    def get_share_url(self, obj) -> str | None:
        return article_share_url(obj.slug)

    def get_village(self, obj) -> str:
        return ArticleFeedSerializer(context=self.context).get_village(obj)

    def get_subdistrict(self, obj) -> str:
        return ArticleFeedSerializer(context=self.context).get_subdistrict(obj)

    @extend_schema_field(ArticleMediaSerializer(many=True))
    def get_media_items(self, obj):
        return ArticleFeedSerializer(context=self.context).get_media_items(obj)

    @extend_schema_field(OpenApiTypes.URI)
    def get_tts_url(self, obj) -> str:
        from apps.articles.models import TTSCache
        qs = TTSCache.objects.filter(content_type='article', object_id=obj.id, status='success').order_by('-created_at')
        if not qs.exists():
            return ''
        tts = qs.first()
        try:
            request = self.context.get('request')
            return request.build_absolute_uri(tts.file.url) if request else tts.file.url
        except Exception:
            return ''


class ArticleCommentCreateSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=1000, trim_whitespace=True)
    parent_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_content(self, value):
        text = str(value or '').strip()
        if not text:
            raise serializers.ValidationError('Comment cannot be empty.')
        return text


class ArticleCommentEditSerializer(serializers.Serializer):
    content = serializers.CharField(max_length=1000, trim_whitespace=True)

    def validate_content(self, value):
        text = str(value or '').strip()
        if not text:
            raise serializers.ValidationError('Comment cannot be empty.')
        return text


class ArticleCommentReportCreateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=ArticleCommentReport.Reason.choices)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000, trim_whitespace=True)


class ArticleReportCreateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=ArticleReport.Reason.choices)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000, trim_whitespace=True)


class ArticleReportSerializer(serializers.ModelSerializer):
    article_id = serializers.UUIDField(source='article.id', read_only=True)

    class Meta:
        model = ArticleReport
        fields = ['id', 'article_id', 'reason', 'notes', 'status', 'created_at', 'updated_at']
        read_only_fields = fields


class ArticleReportAdminSerializer(serializers.ModelSerializer):
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    article_title = serializers.CharField(source='article.title', read_only=True)
    reporter_id = serializers.SerializerMethodField()
    reporter_email = serializers.SerializerMethodField()
    reporter_display = serializers.SerializerMethodField()

    class Meta:
        model = ArticleReport
        fields = [
            'id',
            'article_id',
            'article_title',
            'reporter_id',
            'reporter_email',
            'reporter_display',
            'guest_actor_hash',
            'reason',
            'notes',
            'status',
            'reviewed_by',
            'reviewed_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_id(self, obj):
        return str(obj.reporter_id) if obj.reporter_id else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_email(self, obj):
        return obj.reporter.email if obj.reporter else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_display(self, obj):
        if obj.reporter:
            return obj.reporter.email
        if obj.guest_actor_hash:
            return f'Guest device: {obj.guest_actor_hash[:12]}'
        return ''


class ArticleCommentAuthorSerializer(serializers.Serializer):
    id = serializers.UUIDField(allow_null=True)
    display_name = serializers.CharField()


class ArticleCommentSerializer(serializers.ModelSerializer):
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    author = serializers.SerializerMethodField()
    parent_id = serializers.UUIDField(read_only=True, allow_null=True)
    visibility = serializers.SerializerMethodField()
    replies = serializers.SerializerMethodField()

    class Meta:
        model = ArticleComment
        fields = [
            'id',
            'article_id',
            'content',
            'author',
            'parent_id',
            'status',
            'visibility',
            'created_at',
            'edited_at',
            'replies',
        ]
        read_only_fields = fields

    @extend_schema_field(ArticleCommentAuthorSerializer)
    def get_author(self, obj):
        if obj.status == ArticleComment.Status.DELETED:
            return {'id': None, 'display_name': 'Deleted user'}
        author = getattr(obj, 'author', None)
        return {
            'id': str(getattr(author, 'id', '') or obj.author_id),
            'display_name': getattr(author, 'display_name', 'VARADHI User'),
        }

    @extend_schema_field(OpenApiTypes.STR)
    def get_visibility(self, obj):
        if obj.status == ArticleComment.Status.PUBLISHED:
            return 'public'
        if obj.status in {ArticleComment.Status.PENDING, ArticleComment.Status.HELD}:
            return 'author_only'
        if obj.status == ArticleComment.Status.DELETED:
            return 'public_tombstone'
        return 'hidden'

    @extend_schema_field({
        'type': 'array',
        'items': {'type': 'object'},
    })
    def get_replies(self, obj):
        replies = getattr(obj, 'visible_replies', None)
        if replies is None:
            return []
        return ArticleCommentSerializer(replies, many=True, context=self.context).data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.status == ArticleComment.Status.DELETED:
            data['content'] = 'Comment deleted'
        return data


class ArticleCommentReportSerializer(serializers.ModelSerializer):
    comment_id = serializers.UUIDField(source='comment.id', read_only=True)

    class Meta:
        model = ArticleCommentReport
        fields = ['id', 'comment_id', 'reason', 'notes', 'status', 'created_at', 'updated_at']
        read_only_fields = fields


class ArticleCommentAdminSerializer(serializers.ModelSerializer):
    author_email = serializers.SerializerMethodField()
    article_title = serializers.SerializerMethodField()
    parent_id = serializers.UUIDField(read_only=True, allow_null=True)
    report_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = ArticleComment
        fields = [
            'id',
            'article',
            'article_title',
            'author',
            'author_email',
            'parent_id',
            'content',
            'status',
            'moderation_reason',
            'reviewed_by',
            'reviewed_at',
            'edited_at',
            'deleted_at',
            'deleted_by',
            'delete_reason',
            'report_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_author_email(self, obj):
        return obj.author.email if obj.author else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_article_title(self, obj):
        return obj.article.title if obj.article else ''


class ArticleCommentReportAdminSerializer(serializers.ModelSerializer):
    comment_preview = serializers.SerializerMethodField()
    reporter_email = serializers.SerializerMethodField()

    class Meta:
        model = ArticleCommentReport
        fields = [
            'id',
            'comment',
            'comment_preview',
            'reporter',
            'reporter_email',
            'reason',
            'notes',
            'status',
            'reviewed_by',
            'reviewed_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_comment_preview(self, obj):
        return (obj.comment.content or '')[:120] if obj.comment else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_reporter_email(self, obj):
        return obj.reporter.email if obj.reporter else ''


class ArticleCommentModerationLogAdminSerializer(serializers.ModelSerializer):
    comment_preview = serializers.SerializerMethodField()
    article_id = serializers.UUIDField(source='comment.article.id', read_only=True)
    article_title = serializers.CharField(source='comment.article.title', read_only=True)
    actor_id = serializers.UUIDField(source='actor.id', read_only=True, allow_null=True)
    actor_email = serializers.EmailField(source='actor.email', read_only=True, allow_null=True)

    class Meta:
        model = ArticleCommentModerationLog
        fields = [
            'id',
            'comment',
            'comment_preview',
            'article_id',
            'article_title',
            'from_status',
            'to_status',
            'actor_id',
            'actor_email',
            'source',
            'reason',
            'metadata',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_comment_preview(self, obj):
        return (obj.comment.content or '')[:120] if obj.comment else ''


class CanonicalLocationSerializerMixin:
    def _validate_canonical_location(self, attrs):
        if not any(field in attrs for field in LocationReferenceService.CANONICAL_FIELDS):
            return attrs
        try:
            LocationReferenceService.validate_values(
                state=attrs.get('canonical_state'),
                district=attrs.get('canonical_district'),
                subdistrict=attrs.get('canonical_subdistrict'),
                village=attrs.get('canonical_village'),
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)
        return attrs

    def _sync_canonical_location(self, validated_data):
        if any(validated_data.get(field) is not None for field in LocationReferenceService.CANONICAL_FIELDS):
            try:
                LocationReferenceService.sync_payload(validated_data)
            except DjangoValidationError as exc:
                raise serializers.ValidationError(exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)


class ArticleCoverageSerializerMixin:
    coverage_level = serializers.CharField(required=False)

    def validate_coverage_level(self, value):
        normalized = str(value or '').strip().lower()
        valid = {choice.value for choice in Article.CoverageLevel}
        if normalized not in valid:
            raise serializers.ValidationError('coverage_level must be one of: local, district, state, global.')
        return normalized

    def _metadata_value(self, key: str) -> str:
        try:
            metadata = getattr(self.instance, 'metadata', None) or {}
            return str(metadata.get(key) or '').strip()
        except Exception:
            return ''

    def _candidate_location_value(self, attrs, key: str, fallback: str = '') -> str:
        if key in attrs:
            return str(attrs.get(key) or '').strip()
        return fallback

    def _coverage_location_snapshot(self, attrs) -> dict:
        instance = getattr(self, 'instance', None)
        return {
            'state': self._candidate_location_value(attrs, 'state', getattr(instance, 'state', '') or ''),
            'district': self._candidate_location_value(attrs, 'district', getattr(instance, 'district', '') or ''),
            'city': self._candidate_location_value(attrs, 'city', self._metadata_value('city')),
            'village': self._candidate_location_value(attrs, 'village', self._metadata_value('village')),
            'subdistrict': self._candidate_location_value(attrs, 'subdistrict', self._metadata_value('subdistrict')),
            'canonical_state': attrs.get('canonical_state', getattr(instance, 'canonical_state', None)),
            'canonical_district': attrs.get('canonical_district', getattr(instance, 'canonical_district', None)),
            'canonical_subdistrict': attrs.get('canonical_subdistrict', getattr(instance, 'canonical_subdistrict', None)),
            'canonical_village': attrs.get('canonical_village', getattr(instance, 'canonical_village', None)),
        }

    def _infer_coverage_level(self, attrs) -> str:
        location = self._coverage_location_snapshot(attrs)
        if location['canonical_village'] or location['canonical_subdistrict'] or location['village'] or location['subdistrict'] or location['city']:
            return Article.CoverageLevel.LOCAL
        if location['canonical_district'] or location['district']:
            return Article.CoverageLevel.DISTRICT
        if location['canonical_state'] or location['state']:
            return Article.CoverageLevel.STATE
        return Article.CoverageLevel.GLOBAL

    def _validate_coverage_location(self, attrs):
        coverage_level = attrs.get('coverage_level')
        if not coverage_level:
            return attrs

        location = self._coverage_location_snapshot(attrs)
        state_present = bool(
            location['canonical_state']
            or location['canonical_district']
            or location['canonical_subdistrict']
            or location['canonical_village']
            or location['state']
        )
        district_present = bool(location['canonical_district'] or location['canonical_subdistrict'] or location['canonical_village'] or location['district'])
        local_present = bool(
            location['canonical_village']
            or location['canonical_subdistrict']
            or location['village']
            or location['subdistrict']
            or location['city']
        )

        if coverage_level == Article.CoverageLevel.LOCAL and not local_present:
            raise serializers.ValidationError({'coverage_level': 'LOCAL coverage requires a local location: village, subdistrict, city, canonical village, or canonical subdistrict.'})
        if coverage_level == Article.CoverageLevel.DISTRICT and not district_present:
            raise serializers.ValidationError({'coverage_level': 'DISTRICT coverage requires district or matching canonical district location.'})
        if coverage_level == Article.CoverageLevel.STATE and not state_present:
            raise serializers.ValidationError({'coverage_level': 'STATE coverage requires state or matching canonical state location.'})
        return attrs


class ArticleCreateSerializer(TopStorySerializerMixin, ArticleCoverageSerializerMixin, CanonicalLocationSerializerMixin, serializers.ModelSerializer):
    """Admin/contributor article creation and update."""
    coverage_level = serializers.CharField(required=False)
    thumbnail_upload = serializers.ImageField(required=False, write_only=True)
    video_upload = serializers.FileField(required=False, write_only=True)
    media_items = ArticleMediaInputSerializer(many=True, required=False, write_only=True)
    city = serializers.CharField(required=False, allow_blank=True, write_only=True)
    village = serializers.CharField(required=False, allow_blank=True, write_only=True)
    subdistrict = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = Article
        fields = [
            'title', 'summary', 'content', 'thumbnail_url', 'thumbnail_upload',
            'media_type', 'video_url', 'video_upload', 'video_duration_seconds',
            'media_items',
            'category', 'language', 'is_featured', 'is_breaking',
            'is_top_story', 'top_story_priority', 'top_story_expires_at',
            'status', 'scheduled_at',
            'seo_title', 'seo_description', 'seo_tags',
            'source_url', 'source_name',
            'state', 'district', 'city', 'village', 'subdistrict',
            'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village',
            'priority_score', 'location_tags', 'coverage_level',
        ]

    def validate_scheduled_at(self, value):
        from django.utils import timezone
        if value and value <= timezone.now():
            raise serializers.ValidationError('Scheduled time must be in the future.')
        return value

    def validate(self, attrs):
        if attrs.get('status') == Article.StatusChoice.SCHEDULED:
            if not attrs.get('scheduled_at'):
                raise serializers.ValidationError({
                    'scheduled_at': 'scheduled_at is required when status is "scheduled".'
                })
        media_items = attrs.get('media_items')
        if media_items is not None:
            max_items = int(getattr(settings, 'ARTICLE_MAX_MEDIA_ITEMS', 10) or 10)
            if len(media_items) > max_items:
                raise serializers.ValidationError({
                    'media_items': f'Article can contain at most {max_items} media items.'
                })
        attrs = self._validate_article_video(attrs)
        attrs = self._validate_canonical_location(attrs)
        return self._validate_coverage_location(attrs)

    def create(self, validated_data):
        from django.utils import timezone
        import uuid as _uuid
        thumbnail_upload = validated_data.pop('thumbnail_upload', None)
        video_upload = validated_data.pop('video_upload', None)
        media_items = validated_data.pop('media_items', [])
        location_metadata = {
            key: validated_data.pop(key, '')
            for key in ('city', 'village', 'subdistrict')
            if key in validated_data
        }
        if thumbnail_upload:
            validated_data['thumbnail_url'] = self._save_thumbnail_upload(thumbnail_upload)
        if video_upload:
            validated_data['video_url'] = self._save_video_upload(video_upload)
            validated_data['media_type'] = Article.MediaType.VIDEO
        if validated_data.get('video_url'):
            validated_data['media_type'] = Article.MediaType.VIDEO
        validated_data['slug'] = self._generate_unique_slug(validated_data['title'])
        if validated_data.get('status') == Article.StatusChoice.PUBLISHED and not validated_data.get('published_at'):
            validated_data['published_at'] = timezone.now()
        if location_metadata:
            metadata = dict(validated_data.get('metadata') or {})
            for key, value in location_metadata.items():
                value = str(value or '').strip()
                if value:
                    metadata[key] = value
                    tags = validated_data.setdefault('location_tags', [])
                    if value not in tags:
                        tags.append(value)
            validated_data['metadata'] = metadata
        self._sync_canonical_location(validated_data)
        if validated_data.get('source_url'):
            validated_data['url_hash'] = hashlib.md5(
                validated_data['source_url'].encode(),
                usedforsecurity=False,
            ).hexdigest()
        # Compute featured/breaking flags for admin-created/imported articles
        try:
            from .flags import compute_article_flags
            flags = compute_article_flags({
                'title': validated_data.get('title'),
                'published_at': validated_data.get('published_at'),
                'breaking': validated_data.get('breaking'),
                'top_headline': validated_data.get('top_headline'),
                'popularity': validated_data.get('popularity'),
            })
            validated_data.setdefault('is_featured', flags.get('is_featured', False))
            validated_data.setdefault('is_breaking', flags.get('is_breaking', False))
        except Exception:
            pass
        article = super().create(validated_data)
        self._replace_media_items(article, media_items)
        return article

    def _replace_media_items(self, article, media_items):
        if media_items is None:
            return
        max_items = int(getattr(settings, 'ARTICLE_MAX_MEDIA_ITEMS', 10) or 10)
        if len(media_items) > max_items:
            raise serializers.ValidationError({
                'media_items': f'Article can contain at most {max_items} media items.'
            })
        if not media_items:
            return

        ArticleMedia.objects.filter(article=article).delete()
        created = []
        for index, item in enumerate(media_items):
            media_type = item['media_type']
            url = item['url']
            thumbnail_url = item.get('thumbnail_url') or (url if media_type == Article.MediaType.IMAGE else '')
            created.append(ArticleMedia(
                article=article,
                media_type=media_type,
                url=url,
                thumbnail_url=thumbnail_url,
                caption=item.get('caption', ''),
                sort_order=item.get('sort_order', index),
                is_primary=bool(item.get('is_primary', False)),
            ))

        if not any(item.is_primary for item in created):
            created[0].is_primary = True
        ArticleMedia.objects.bulk_create(created)
        self._sync_primary_article_media(article)

    @staticmethod
    def _sync_primary_article_media(article):
        primary = article.media_items.order_by('-is_primary', 'sort_order', 'created_at', 'id').first()
        if not primary:
            return
        updates = []
        primary_url = primary.resolved_url
        if primary.media_type == Article.MediaType.VIDEO:
            if article.media_type != Article.MediaType.VIDEO:
                article.media_type = Article.MediaType.VIDEO
                updates.append('media_type')
            if primary_url and article.video_url != primary_url:
                article.video_url = primary_url
                updates.append('video_url')
            if primary.thumbnail_url and article.thumbnail_url != primary.thumbnail_url:
                article.thumbnail_url = primary.thumbnail_url
                updates.append('thumbnail_url')
        else:
            if article.media_type != Article.MediaType.IMAGE and not article.video_url:
                article.media_type = Article.MediaType.IMAGE
                updates.append('media_type')
            if primary_url and article.thumbnail_url != primary_url:
                article.thumbnail_url = primary_url
                updates.append('thumbnail_url')
        if updates:
            article.save(update_fields=list(dict.fromkeys([*updates, 'updated_at'])))

    def _save_video_upload(self, upload) -> str:
        from apps.ugc.validators.media_validator import validate_uploaded_media

        validation = validate_uploaded_media(upload, 'VIDEO')
        if not validation.valid:
            raise serializers.ValidationError({'video_upload': validation.errors})
        suffix = Path(getattr(upload, 'name', '')).suffix.lower()
        if suffix not in {'.mp4', '.mov', '.webm'}:
            suffix = {
                'video/mp4': '.mp4',
                'video/quicktime': '.mov',
                'video/webm': '.webm',
            }.get(getattr(upload, 'content_type', ''), '.mp4')
        saved_path = default_storage.save(f'articles/videos/{uuid.uuid4().hex}{suffix}', upload)
        if not default_storage.exists(saved_path):
            raise serializers.ValidationError({
                'video_upload': 'Video upload could not be verified in storage.'
            })
        video_url = default_storage.url(saved_path)
        request = self.context.get('request')
        if request and video_url.startswith('/'):
            return request.build_absolute_uri(video_url)
        return video_url

    def _validate_article_video(self, attrs):
        skip_youtube_validation = bool(attrs.pop('_skip_youtube_validation', False))
        duration = attrs.get('video_duration_seconds')
        if duration is not None:
            max_duration = int(getattr(settings, 'ARTICLE_VIDEO_MAX_DURATION_SECONDS', 120) or 120)
            if int(duration or 0) > max_duration:
                raise serializers.ValidationError({
                    'video_duration_seconds': f'Article videos must be {max_duration} seconds or shorter.'
                })
        media_type = attrs.get('media_type')
        has_video = bool(attrs.get('video_upload') or attrs.get('video_url'))
        if not has_video:
            has_video = any(
                item.get('media_type') == Article.MediaType.VIDEO
                for item in attrs.get('media_items') or []
            )
        if media_type == Article.MediaType.VIDEO and not has_video:
            raise serializers.ValidationError({
                'video_url': 'Provide video_url or video_upload when media_type is video.'
            })
        video_url = attrs.get('video_url')
        if video_url and not skip_youtube_validation:
            try:
                YouTubeValidationService.validate_publicly_playable(video_url)
            except ValueError as exc:
                raise serializers.ValidationError({'video_url': str(exc)}) from exc
        if skip_youtube_validation:
            return attrs
        for index, item in enumerate(attrs.get('media_items') or []):
            if item.get('media_type') != Article.MediaType.VIDEO:
                continue
            try:
                YouTubeValidationService.validate_publicly_playable(item.get('url'))
            except ValueError as exc:
                raise serializers.ValidationError({f'media_items[{index}].url': str(exc)}) from exc
        return attrs
    def _save_thumbnail_upload(self, upload) -> str:
        suffix = Path(getattr(upload, 'name', '')).suffix.lower()
        if suffix not in {'.jpg', '.jpeg', '.png', '.webp'}:
            suffix = {
                'image/jpeg': '.jpg',
                'image/png': '.png',
                'image/webp': '.webp',
            }.get(getattr(upload, 'content_type', ''), '.jpg')
        if suffix == '.jpeg':
            suffix = '.jpg'

        saved_path = default_storage.save(f'articles/thumbnails/{uuid.uuid4().hex}{suffix}', upload)
        if not default_storage.exists(saved_path):
            raise serializers.ValidationError({
                'thumbnail_upload': 'Thumbnail upload could not be verified in storage.'
            })
        thumbnail_url = default_storage.url(saved_path)
        request = self.context.get('request')
        if request and thumbnail_url.startswith('/'):
            return request.build_absolute_uri(thumbnail_url)
        return thumbnail_url

    def _generate_unique_slug(self, title: str) -> str:
        base_slug = slugify(title)[:480]
        slug = base_slug
        counter = 1
        while Article.objects.filter(slug=slug).exists():
            slug = f'{base_slug}-{counter}'
            counter += 1
        return slug


class ArticleEditorialQueueSerializer(serializers.ModelSerializer):
    author_email = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()

    class Meta:
        model = Article
        fields = [
            'id',
            'title',
            'slug',
            'status',
            'author_email',
            'category_name',
            'language',
            'coverage_level',
            'is_breaking',
            'is_featured',
            'created_at',
            'updated_at',
        ]

    @extend_schema_field(OpenApiTypes.STR)
    def get_author_email(self, obj):
        return obj.author.email if obj.author else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_category_name(self, obj):
        return obj.category.name if obj.category else ''


class ArticleReactionAdminSerializer(serializers.ModelSerializer):
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    article_title = serializers.CharField(source='article.title', read_only=True)
    user_id = serializers.UUIDField(source='user.id', read_only=True, allow_null=True)
    user_email = serializers.SerializerMethodField()
    actor_type = serializers.SerializerMethodField()
    guest_actor_hash_preview = serializers.SerializerMethodField()

    class Meta:
        model = ArticleReaction
        fields = [
            'id',
            'article_id',
            'article_title',
            'user_id',
            'user_email',
            'actor_type',
            'guest_actor_hash_preview',
            'reaction_type',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_user_email(self, obj):
        return obj.user.email if obj.user else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_actor_type(self, obj):
        return 'user' if obj.user_id else 'guest'

    @extend_schema_field(OpenApiTypes.STR)
    def get_guest_actor_hash_preview(self, obj):
        if not obj.guest_actor_hash:
            return ''
        return f'{obj.guest_actor_hash[:12]}...'


class ArticleWorkflowLogAdminSerializer(serializers.ModelSerializer):
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    article_title = serializers.CharField(source='article.title', read_only=True)
    actor_id = serializers.UUIDField(source='actor.id', read_only=True, allow_null=True)
    actor_email = serializers.EmailField(source='actor.email', read_only=True, allow_null=True)

    class Meta:
        model = ArticleWorkflowLog
        fields = [
            'id',
            'article_id',
            'article_title',
            'actor_id',
            'actor_email',
            'action',
            'old_status',
            'new_status',
            'notes',
            'created_at',
        ]
        read_only_fields = fields


class ReadingHistoryAdminSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    article_title = serializers.CharField(source='article.title', read_only=True)
    article_slug = serializers.CharField(source='article.slug', read_only=True)

    class Meta:
        model = ReadingHistory
        fields = [
            'id',
            'user_id',
            'user_email',
            'article_id',
            'article_title',
            'article_slug',
            'created_at',
        ]
        read_only_fields = fields


class TTSCacheAdminSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = TTSCache
        fields = [
            'id',
            'content_hash',
            'content_type',
            'object_id',
            'file_url',
            'status',
            'failure_reason',
            'attempts',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_file_url(self, obj):
        try:
            return obj.file.url if obj.file else ''
        except Exception:
            return ''


class TTSMetricsAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = TTSMetrics
        fields = [
            'id',
            'date',
            'generated',
            'cache_hits',
            'cache_misses',
            'failures',
        ]
        read_only_fields = fields


class RecommendationStatsAdminSerializer(serializers.ModelSerializer):
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    article_title = serializers.CharField(source='article.title', read_only=True)
    article_slug = serializers.CharField(source='article.slug', read_only=True)
    ctr = serializers.SerializerMethodField()
    average_dwell_seconds = serializers.SerializerMethodField()

    class Meta:
        model = RecommendationStats
        fields = [
            'id',
            'date',
            'article_id',
            'article_title',
            'article_slug',
            'impressions',
            'clicks',
            'dwell_seconds',
            'ctr',
            'average_dwell_seconds',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.FLOAT)
    def get_ctr(self, obj):
        if not obj.impressions:
            return 0.0
        return round(obj.clicks / obj.impressions, 4)

    @extend_schema_field(OpenApiTypes.FLOAT)
    def get_average_dwell_seconds(self, obj):
        if not obj.clicks:
            return 0.0
        return round(obj.dwell_seconds / obj.clicks, 2)


class ArticleAdminSerializer(AbsoluteThumbnailURLMixin, serializers.ModelSerializer):
    author_email = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()
    city = serializers.SerializerMethodField()
    village = serializers.SerializerMethodField()
    subdistrict = serializers.SerializerMethodField()
    media_items = ArticleMediaSerializer(many=True, read_only=True)

    class Meta:
        model = Article
        fields = [
            'id',
            'title',
            'slug',
            'summary',
            'content',
            'thumbnail_url',
            'media_type',
            'video_url',
            'video_duration_seconds',
            'media_items',
            'category',
            'category_name',
            'author_email',
            'is_top_story', 'top_story_priority', 'top_story_expires_at',
            'language',
            'status',
            'is_featured',
            'is_breaking',
            'scheduled_at',
            'published_at',
            'seo_title',
            'seo_description',
            'seo_tags',
            'source_url',
            'source_name',
            'state',
            'district',
            'city',
            'village',
            'subdistrict',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
            'priority_score',
            'coverage_level',
            'comment_count',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'slug',
            'author_email',
            'category_name',
            'status',
            'published_at',
            'comment_count',
            'created_at',
            'updated_at',
        ]

    @extend_schema_field(OpenApiTypes.STR)
    def get_author_email(self, obj):
        return obj.author.email if obj.author else ''

    @extend_schema_field(OpenApiTypes.STR)
    def get_category_name(self, obj):
        return obj.category.name if obj.category else ''

    def _metadata_location(self, obj, key: str) -> str:
        metadata = getattr(obj, 'metadata', None) or {}
        return str(metadata.get(key) or '')

    @extend_schema_field(OpenApiTypes.STR)
    def get_city(self, obj):
        return self._metadata_location(obj, 'city')

    @extend_schema_field(OpenApiTypes.STR)
    def get_village(self, obj):
        return ArticleFeedSerializer(context=self.context).get_village(obj)

    @extend_schema_field(OpenApiTypes.STR)
    def get_subdistrict(self, obj):
        return self._metadata_location(obj, 'subdistrict')


class ArticleAdminUpdateSerializer(TopStorySerializerMixin, ArticleCoverageSerializerMixin, CanonicalLocationSerializerMixin, serializers.ModelSerializer):
    """Editable fields for admin article PATCH requests."""
    coverage_level = serializers.CharField(required=False)
    thumbnail_upload = serializers.ImageField(required=False, write_only=True)
    video_upload = serializers.FileField(required=False, write_only=True)
    media_items = ArticleMediaInputSerializer(many=True, required=False, write_only=True)
    city = serializers.CharField(required=False, allow_blank=True, write_only=True)
    village = serializers.CharField(required=False, allow_blank=True, write_only=True)
    subdistrict = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = Article
        fields = [
            'title',
            'is_top_story', 'top_story_priority', 'top_story_expires_at',
            'summary',
            'content',
            'thumbnail_url',
            'thumbnail_upload',
            'media_type',
            'video_url',
            'video_upload',
            'video_duration_seconds',
            'media_items',
            'category',
            'language',
            'is_featured',
            'is_breaking',
            'scheduled_at',
            'seo_title',
            'seo_description',
            'seo_tags',
            'source_url',
            'source_name',
            'state',
            'district',
            'city',
            'village',
            'subdistrict',
            'canonical_state',
            'canonical_district',
            'canonical_subdistrict',
            'canonical_village',
            'priority_score',
            'coverage_level',
        ]

    def validate(self, attrs):
        helper = ArticleCreateSerializer(context=self.context)
        candidate = dict(attrs)
        if self.instance:
            candidate.setdefault('media_type', self.instance.media_type)
            if not candidate.get('video_url') and self.instance.video_url:
                candidate['video_url'] = self.instance.video_url
                candidate['_skip_youtube_validation'] = 'media_items' not in attrs
        helper._validate_article_video(candidate)
        if attrs.get('media_items') is not None:
            max_items = int(getattr(settings, 'ARTICLE_MAX_MEDIA_ITEMS', 10) or 10)
            if len(attrs['media_items']) > max_items:
                raise serializers.ValidationError({
                    'media_items': f'Article can contain at most {max_items} media items.'
                })
        attrs = self._validate_canonical_location(attrs)
        return self._validate_coverage_location(attrs)

    def update(self, instance, validated_data):
        thumbnail_upload = validated_data.pop('thumbnail_upload', None)
        video_upload = validated_data.pop('video_upload', None)
        media_items = validated_data.pop('media_items', None)
        location_metadata = {
            key: validated_data.pop(key, None)
            for key in ('city', 'village', 'subdistrict')
            if key in validated_data
        }
        helper = ArticleCreateSerializer(context=self.context)
        if thumbnail_upload:
            validated_data['thumbnail_url'] = helper._save_thumbnail_upload(
                thumbnail_upload
            )
        if video_upload:
            validated_data['video_url'] = helper._save_video_upload(video_upload)
            validated_data['media_type'] = Article.MediaType.VIDEO
        if validated_data.get('video_url'):
            validated_data['media_type'] = Article.MediaType.VIDEO
        if location_metadata:
            metadata = dict(instance.metadata or {})
            tags = list(instance.location_tags or [])
            for key, value in location_metadata.items():
                value = str(value or '').strip()
                if value:
                    metadata[key] = value
                    if value not in tags:
                        tags.append(value)
                else:
                    metadata.pop(key, None)
            instance.metadata = metadata
            instance.location_tags = tags
        self._sync_canonical_location(validated_data)
        instance = super().update(instance, validated_data)
        if media_items is not None:
            helper._replace_media_items(instance, media_items)
            instance.refresh_from_db()
        return instance


class ArticleThumbnailUploadRequestSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255)
    content_type = serializers.CharField(max_length=20)

    def validate_content_type(self, value):
        allowed = {'image/jpeg', 'image/png', 'image/webp'}
        if value not in allowed:
            raise serializers.ValidationError('Allowed content_type values: image/jpeg, image/png, image/webp.')
        return value


class ArticleThumbnailUploadResponseSerializer(serializers.Serializer):
    upload_url = serializers.URLField()
    fields = serializers.DictField(child=serializers.CharField())
    file_url = serializers.URLField()
    key = serializers.CharField()
    expires_in = serializers.IntegerField()
    max_size_bytes = serializers.IntegerField()


class BlogSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = Blog
        fields = [
            'id', 'title', 'slug', 'content', 'thumbnail_url',
            'author_name', 'category',
            'seo_title', 'seo_description', 'seo_tags',
            'published_at', 'view_count',
        ]
        read_only_fields = ['id', 'slug', 'published_at', 'view_count']

    def get_author_name(self, obj) -> str:
        return obj.author.display_name if obj.author else 'VARADHI'

    def validate_content(self, value):
        word_count = len(value.split())
        if word_count > 60:
            raise serializers.ValidationError(
                f'Blog content must be 60 words or fewer. Current: {word_count} words.'
            )
        return value


class BlogAdminSerializer(BlogSerializer):
    class Meta:
        model = Blog
        fields = [
            'id', 'title', 'slug', 'content', 'thumbnail_url',
            'author', 'author_name', 'category',
            'seo_title', 'seo_description', 'seo_tags',
            'is_published', 'scheduled_at', 'published_at', 'view_count',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'author_name', 'published_at', 'view_count', 'created_at', 'updated_at']

    def create(self, validated_data):
        request = self.context.get('request')
        if request and getattr(request, 'user', None) and not validated_data.get('author'):
            validated_data['author'] = request.user
        return super().create(validated_data)


class LiveNewsSerializer(serializers.ModelSerializer):
    language = serializers.RegexField(regex=r'^[a-z]{2,10}$', max_length=10, required=False)

    class Meta:
        model = LiveNews
        fields = [
            'id', 'title', 'youtube_url', 'youtube_video_id',
            'thumbnail_url', 'description', 'channel_name',
            'language',
            'is_active', 'autoplay', 'sort_order',
        ]
        read_only_fields = ['youtube_video_id']

    def validate_youtube_url(self, value):
        video_id = LiveNews.extract_youtube_video_id(value)
        if not video_id:
            raise serializers.ValidationError(
                'Provide a YouTube video URL containing a valid video id.'
            )
        try:
            YouTubeValidationService.validate_publicly_playable(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        qs = LiveNews.objects.filter(youtube_video_id=video_id)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('This live video already exists.')
        return value

    def create(self, validated_data):
        validated_data['youtube_video_id'] = LiveNews.extract_youtube_video_id(
            validated_data.get('youtube_url', '')
        )
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if 'youtube_url' in validated_data:
            validated_data['youtube_video_id'] = LiveNews.extract_youtube_video_id(
                validated_data.get('youtube_url', '')
            )
        return super().update(instance, validated_data)


class EPaperSerializer(serializers.ModelSerializer):
    pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = EPaper
        fields = [
            'id', 'title', 'pdf_url', 'thumbnail_url',
            'edition_date', 'publisher_name', 'language', 'page_count',
        ]

    def get_pdf_url(self, obj) -> str:
        """
        Return pre-signed S3 URL valid for 1 hour.
        Never expose the raw S3 URL — always use pre-signed.
        """
        if obj.pdf_file:
            try:
                return obj.pdf_file.url  # django-storages generates pre-signed URL
            except Exception:
                return ''
        return ''


class EPaperAdminSerializer(serializers.ModelSerializer):
    pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = EPaper
        fields = [
            'id',
            'title',
            'pdf_file',
            'pdf_url',
            'thumbnail_url',
            'edition_date',
            'publisher_name',
            'language',
            'page_count',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'pdf_url', 'created_at', 'updated_at']

    def get_pdf_url(self, obj) -> str:
        if obj.pdf_file:
            try:
                return obj.pdf_file.url
            except Exception:
                return ''
        return ''

from apps.articles.models import TTSCache


class TTSRequestSerializer(serializers.Serializer):
    """Request serializer for TTS generation."""
    content = serializers.CharField()
    language = serializers.CharField(required=False, default='en')
    object_type = serializers.ChoiceField(choices=(('article', 'article'), ('blog', 'blog')), required=False, allow_blank=True)
    object_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_content(self, value: str) -> str:
        """Ensure content length is within allowed limits."""
        max_len = 5000
        if len(value) > max_len:
            raise serializers.ValidationError(f'Content length must be <= {max_len} characters.')
        return value

    force_regenerate = serializers.BooleanField(required=False, default=False)


class TTSSerializer(serializers.ModelSerializer):
    """Serializer for returning TTS cache info."""
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = TTSCache
        fields = ['id', 'content_hash', 'file_url', 'created_at']

    @extend_schema_field(OpenApiTypes.URI)
    def get_file_url(self, obj) -> str:
        request = self.context.get('request')
        if not obj.file:
            return ''
        try:
            url = obj.file.url
        except Exception:
            url = ''
        if request and url:
            return request.build_absolute_uri(url)
        return url


class NewsVideoSerializer(serializers.ModelSerializer):
    share_url = serializers.SerializerMethodField()

    class Meta:
        model = NewsVideo
        fields = [
            'id', 'created_at', 'updated_at', 'title', 'youtube_video_id', 'youtube_url',
            'video_url', 'thumbnail_url', 'description', 'channel_name', 'published_at',
            'is_live', 'is_trending', 'is_breaking', 'is_short', 'video_priority',
            'state', 'district', 'city', 'subdistrict', 'village', 'location_tags',
            'coverage_level', 'language', 'views_count', 'likes_count', 'concurrent_viewers', 'duration_seconds',
            'share_url',
        ]

    @extend_schema_field(OpenApiTypes.URI)
    def get_share_url(self, obj) -> str:
        return video_share_url(obj.id)


class ShortsVideoSerializer(serializers.ModelSerializer):
    share_url = serializers.SerializerMethodField()

    class Meta:
        model = NewsVideo
        fields = [
            'id', 'title', 'thumbnail_url', 'youtube_video_id', 'youtube_url', 'video_url',
            'is_live', 'is_breaking', 'is_trending', 'channel_name', 'video_priority',
            'is_short', 'duration_seconds', 'state', 'district', 'city', 'subdistrict',
            'village', 'location_tags', 'coverage_level', 'share_url',
        ]

    @extend_schema_field(OpenApiTypes.URI)
    def get_share_url(self, obj) -> str:
        return video_share_url(obj.id)

class AdminNewsVideoSerializer(serializers.ModelSerializer):
    video_upload = serializers.FileField(source='video_file', required=False, write_only=True)
    thumbnail_upload = serializers.ImageField(source='thumbnail_file', required=False, write_only=True)
    coverage_level = serializers.CharField(required=False)

    class Meta:
        model = NewsVideo
        fields = [
            'id', 'title', 'youtube_video_id', 'youtube_url', 'video_url', 'video_upload',
            'thumbnail_url', 'thumbnail_upload', 'description', 'channel_name', 'published_at',
            'is_live', 'is_trending', 'is_breaking', 'is_short', 'video_priority',
            'state', 'district', 'city', 'subdistrict', 'village', 'location_tags', 'coverage_level', 'language',
            'views_count', 'likes_count', 'concurrent_viewers', 'duration_seconds',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']
        extra_kwargs = {
            'youtube_video_id': {'required': False, 'allow_blank': True},
            'youtube_url': {'required': False, 'allow_blank': True},
            'video_url': {'required': False, 'allow_blank': True},
            'thumbnail_url': {'required': False, 'allow_blank': True},
            'description': {'required': False, 'allow_blank': True},
            'channel_name': {'required': False, 'allow_blank': True},
            'state': {'required': False, 'allow_blank': True, 'allow_null': True},
            'district': {'required': False, 'allow_blank': True},
            'city': {'required': False, 'allow_blank': True},
            'subdistrict': {'required': False, 'allow_blank': True},
            'village': {'required': False, 'allow_blank': True},
            'location_tags': {'required': False},
            'coverage_level': {'required': False},
        }

    def validate_coverage_level(self, value):
        normalized = str(value or '').strip().lower()
        valid = {choice.value for choice in NewsVideo.CoverageLevel}
        if normalized not in valid:
            raise serializers.ValidationError('coverage_level must be one of: local, district, state, global.')
        return normalized

    def validate(self, attrs):
        attrs = super().validate(attrs)
        video_file = attrs.get('video_file', getattr(self.instance, 'video_file', None))
        youtube_url = attrs.get('youtube_url', getattr(self.instance, 'youtube_url', '')) or ''
        video_url = attrs.get('video_url', getattr(self.instance, 'video_url', '')) or ''
        if not video_file and not youtube_url and not video_url:
            raise serializers.ValidationError({
                'video_upload': 'Provide video_upload, video_url, or youtube_url.'
            })
        if video_file:
            from apps.ugc.validators.media_validator import validate_uploaded_media

            validation = validate_uploaded_media(video_file, 'VIDEO')
            if not validation.valid:
                raise serializers.ValidationError({'video_upload': validation.errors})
        if attrs.get('youtube_url'):
            try:
                YouTubeValidationService.validate_publicly_playable(attrs['youtube_url'])
            except ValueError as exc:
                raise serializers.ValidationError({'youtube_url': str(exc)}) from exc
        if attrs.get('video_url'):
            try:
                YouTubeValidationService.validate_publicly_playable(attrs['video_url'])
            except ValueError as exc:
                raise serializers.ValidationError({'video_url': str(exc)}) from exc
        if 'location_tags' in attrs and attrs.get('location_tags') is None:
            attrs['location_tags'] = []
        coverage_level = attrs.get('coverage_level', getattr(self.instance, 'coverage_level', NewsVideo.CoverageLevel.GLOBAL))
        coverage_level = str(coverage_level or NewsVideo.CoverageLevel.GLOBAL).strip().lower()
        state = (attrs.get('state', getattr(self.instance, 'state', '')) or '').strip()
        district = (attrs.get('district', getattr(self.instance, 'district', '')) or '').strip()
        city = (attrs.get('city', getattr(self.instance, 'city', '')) or '').strip()
        subdistrict = (attrs.get('subdistrict', getattr(self.instance, 'subdistrict', '')) or '').strip()
        village = (attrs.get('village', getattr(self.instance, 'village', '')) or '').strip()

        if coverage_level == NewsVideo.CoverageLevel.STATE and not state:
            raise serializers.ValidationError({'coverage_level': 'STATE coverage requires state.'})
        if coverage_level == NewsVideo.CoverageLevel.DISTRICT and (not state or not district):
            raise serializers.ValidationError({'coverage_level': 'DISTRICT coverage requires state and district.'})
        if coverage_level == NewsVideo.CoverageLevel.LOCAL:
            if not state or not district:
                raise serializers.ValidationError({'coverage_level': 'LOCAL coverage requires state and district.'})
            if not any([city, subdistrict, village]):
                raise serializers.ValidationError({'coverage_level': 'LOCAL coverage requires a local location: city, subdistrict, or village.'})
        attrs['coverage_level'] = coverage_level
        return attrs

    def create(self, validated_data):
        uploaded_file = validated_data.get('video_file')
        if not validated_data.get('published_at'):
            validated_data['published_at'] = timezone.now()
        if validated_data.get('video_url') and not validated_data.get('youtube_url'):
            validated_data['youtube_url'] = validated_data['video_url']
        video = super().create(validated_data)
        if uploaded_file:
            self._enqueue_processing(video.id)
        return video

    def update(self, instance, validated_data):
        uploaded_file = validated_data.get('video_file')
        if validated_data.get('video_url') and not validated_data.get('youtube_url'):
            validated_data['youtube_url'] = validated_data['video_url']
        video = super().update(instance, validated_data)
        if uploaded_file:
            self._enqueue_processing(video.id, force_thumbnail=not bool(validated_data.get('thumbnail_file')))
        return video

    @staticmethod
    def _enqueue_processing(video_id, *, force_thumbnail: bool = False) -> None:
        if not getattr(settings, 'ENABLE_VIDEO_PROCESSING', True):
            return
        try:
            from apps.articles.tasks import process_news_video_metadata

            queue = str(getattr(settings, 'VIDEO_PROCESSING_TASK_QUEUE', getattr(settings, 'SMS_TASK_QUEUE', 'default')) or 'default')
            transaction.on_commit(
                lambda: process_news_video_metadata.apply_async(
                    args=[str(video_id)],
                    kwargs={'force_thumbnail': force_thumbnail},
                    queue=queue,
                )
            )
        except Exception:
            # Upload must not fail if Celery is temporarily unavailable.
            import logging

            logging.getLogger(__name__).exception('news_video_processing_enqueue_failed')

class RecommendationEventSerializer(serializers.Serializer):
    article_id = serializers.UUIDField()
    session_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class RecommendationDwellEventSerializer(serializers.Serializer):
    article_id = serializers.UUIDField()
    seconds = serializers.IntegerField()
    session_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class RecommendationMetricsSerializer(serializers.Serializer):
    article_id = serializers.CharField()
    impressions_redis = serializers.IntegerField()
    clicks_redis = serializers.IntegerField()
    dwell_seconds_redis = serializers.IntegerField()
    impressions_db = serializers.IntegerField()
    clicks_db = serializers.IntegerField()
    dwell_seconds_db = serializers.IntegerField()
    ctr = serializers.FloatField()
    quality_score = serializers.FloatField()


class TTSStatsSerializer(serializers.Serializer):
    generated = serializers.IntegerField()
    cache_hits = serializers.IntegerField()
    cache_misses = serializers.IntegerField()
    failures = serializers.IntegerField()


class TTSStatusSerializer(serializers.Serializer):
    task_id = serializers.CharField()
    state = serializers.CharField()
    tts_id = serializers.UUIDField(required=False, allow_null=True)
    file_url = serializers.CharField(required=False, allow_blank=True)
    error = serializers.CharField(required=False, allow_blank=True)


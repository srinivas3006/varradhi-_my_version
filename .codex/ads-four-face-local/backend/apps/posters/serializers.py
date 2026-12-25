from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from apps.core.share_urls import poster_share_url
from apps.posters.models import Poster, PosterCategory, PosterImage


class PosterCategorySerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(max_length=50, validators=[])

    class Meta:
        model = PosterCategory
        fields = [
            'id', 'slug', 'name', 'icon', 'sort_order', 'is_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_slug(self, value):
        value = value.lower()
        queryset = PosterCategory.objects.filter(slug__iexact=value)
        if self.instance:
            queryset = queryset.exclude(id=self.instance.id)
        if queryset.exists():
            raise serializers.ValidationError('A poster category with this slug already exists.')
        return value


class PosterCategorySlugValidationMixin:
    def validate_category(self, value):
        queryset = PosterCategory.objects.filter(slug=value)
        if not self.instance or self.instance.category != value:
            queryset = queryset.filter(is_active=True)
        if not queryset.exists():
            raise serializers.ValidationError('Active poster category not found.')
        return value


class PosterImageSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = PosterImage
        fields = ['id', 'image_url', 'caption', 'sort_order']
        read_only_fields = fields

    @extend_schema_field({'type': 'string'})
    def get_image_url(self, obj) -> str:
        if getattr(obj, 'image', None):
            try:
                url = obj.image.url
            except ValueError:
                url = ''
            if url:
                request = self.context.get('request')
                if request and url.startswith('/'):
                    return request.build_absolute_uri(url)
                return url
        return obj.image_url or ''


class PosterSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField()
    share_url = serializers.SerializerMethodField()

    class Meta:
        model = Poster
        fields = [
            'id',
            'title',
            'category',
            'image_url',
            'thumbnail_url',
            'images',
            'language',
            'festival_name',
            'event_date',
            'share_url',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field({'type': 'string'})
    def get_image_url(self, obj) -> str:
        if getattr(obj, 'image', None):
            try:
                url = obj.image.url
            except ValueError:
                url = ''
            if url:
                request = self.context.get('request')
                if request and url.startswith('/'):
                    return request.build_absolute_uri(url)
                return url
        return obj.image_url or ''

    @extend_schema_field(PosterImageSerializer(many=True))
    def get_images(self, obj):
        images = [image for image in getattr(obj, '_prefetched_objects_cache', {}).get('images', []) if image.is_active]
        if not images and hasattr(obj, 'images'):
            images = list(obj.images.filter(is_active=True).order_by('sort_order', 'created_at', 'id'))
        if images:
            return PosterImageSerializer(images, many=True, context=self.context).data
        primary_url = self.get_image_url(obj)
        if not primary_url:
            return []
        return [
            {
                'id': str(obj.id),
                'image_url': primary_url,
                'caption': '',
                'sort_order': 0,
            }
        ]

    @extend_schema_field({'type': 'string', 'nullable': True})
    def get_share_url(self, obj) -> str | None:
        return poster_share_url(obj.id)


class PosterAdminSerializer(PosterCategorySlugValidationMixin, serializers.ModelSerializer):
    image_url_resolved = serializers.SerializerMethodField()
    images = PosterImageSerializer(many=True, read_only=True)

    class Meta:
        model = Poster
        fields = [
            'id',
            'title',
            'category',
            'image',
            'image_url',
            'image_url_resolved',
            'thumbnail_url',
            'images',
            'language',
            'festival_name',
            'event_date',
            'starts_at',
            'ends_at',
            'is_active',
            'sort_order',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'image_url_resolved', 'images', 'created_at', 'updated_at']

    @extend_schema_field({'type': 'string'})
    def get_image_url_resolved(self, obj) -> str:
        return PosterSerializer(context=self.context).get_image_url(obj)

    def validate(self, attrs):
        starts_at = attrs.get('starts_at', getattr(self.instance, 'starts_at', None))
        ends_at = attrs.get('ends_at', getattr(self.instance, 'ends_at', None))
        if starts_at and ends_at and ends_at <= starts_at:
            raise serializers.ValidationError({'ends_at': 'End time must be later than start time.'})
        return attrs


class PosterImageAdminSerializer(serializers.ModelSerializer):
    image_url_resolved = serializers.SerializerMethodField()

    class Meta:
        model = PosterImage
        fields = [
            'id',
            'poster',
            'image',
            'image_url',
            'image_url_resolved',
            'caption',
            'sort_order',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'poster', 'image_url_resolved', 'created_at', 'updated_at']

    @extend_schema_field({'type': 'string'})
    def get_image_url_resolved(self, obj) -> str:
        return PosterImageSerializer(context=self.context).get_image_url(obj)

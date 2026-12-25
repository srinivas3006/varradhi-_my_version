from rest_framework import serializers
from .models import Category


class CategorySerializer(serializers.ModelSerializer):
    """
    Public category list. Accepts lang query param for translated names.
    """
    display_name = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            'id', 'name', 'slug', 'display_name',
            'icon_url', 'color_hex', 'sort_order',
        ]

    def get_display_name(self, obj) -> str:
        request = self.context.get('request')
        if request is not None and hasattr(request, 'query_params'):
            lang = request.query_params.get('lang', 'en')
        else:
            lang = self.context.get('lang', 'en')
        return obj.get_name_for_language(lang)


class CategoryAdminSerializer(serializers.ModelSerializer):
    """Full serializer for admin create/update."""

    class Meta:
        model = Category
        fields = [
            'id', 'name', 'slug', 'name_translations', 'description',
            'icon_url', 'color_hex', 'sort_order', 'is_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class CategoryAdminRequestSerializer(serializers.ModelSerializer):
    """Admin category create/update payload."""
    name_translations = serializers.DictField(
        child=serializers.CharField(allow_blank=True),
        required=False,
        default=dict,
        help_text='Language map, for example {"te": "స్థానిక వార్తలు", "hi": "स्थानीय समाचार"}.',
    )

    class Meta:
        model = Category
        fields = [
            'name', 'slug', 'name_translations', 'description',
            'icon_url', 'color_hex', 'sort_order', 'is_active',
        ]

    def _unique_queryset(self):
        queryset = Category.all_objects.all()
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        return queryset

    def validate_name(self, value):
        name = value.strip()
        if self._unique_queryset().filter(name=name).exists():
            raise serializers.ValidationError('A category with this name already exists.')
        return name

    def validate_slug(self, value):
        slug = value.strip()
        if self._unique_queryset().filter(slug=slug).exists():
            raise serializers.ValidationError('A category with this slug already exists.')
        return slug

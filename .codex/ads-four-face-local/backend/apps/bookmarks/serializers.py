from rest_framework import serializers
from apps.articles.serializers import ArticleFeedSerializer
from apps.ugc.serializers import UGCFeedItemSerializer
from .models import Bookmark


class BookmarkSerializer(serializers.ModelSerializer):
    article = ArticleFeedSerializer(read_only=True)

    class Meta:
        model = Bookmark
        fields = ['id', 'article', 'created_at']
        read_only_fields = ['id', 'created_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if isinstance(data.get('article'), dict):
            data['article']['is_bookmarked'] = True
        return data


class CombinedBookmarkSerializer(serializers.Serializer):
    """Stable saved-item envelope shared by article and UGC bookmarks."""

    id = serializers.UUIDField()
    feed_item_type = serializers.ChoiceField(choices=['article', 'ugc'])
    content_id = serializers.UUIDField()
    article = ArticleFeedSerializer(allow_null=True, required=False)
    ugc = UGCFeedItemSerializer(allow_null=True, required=False)
    created_at = serializers.DateTimeField()


class BookmarkCreateSerializer(serializers.Serializer):
    article_id = serializers.UUIDField()

    def validate_article_id(self, value):
        from apps.articles.models import Article
        if not Article.objects.filter(
            id=value,
            status=Article.StatusChoice.PUBLISHED,
        ).exists():
            raise serializers.ValidationError('Article not found or not published.')
        return value


class BookmarkAdminSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source='user.id', read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    article_id = serializers.UUIDField(source='article.id', read_only=True)
    article_title = serializers.CharField(source='article.title', read_only=True)
    article_slug = serializers.CharField(source='article.slug', read_only=True)

    class Meta:
        model = Bookmark
        fields = [
            'id',
            'user_id',
            'user_email',
            'article_id',
            'article_title',
            'article_slug',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

from rest_framework import serializers
from apps.articles.serializers import ArticleFeedSerializer
from .models import SearchLog


class SearchResultSerializer(serializers.Serializer):
    """Wrapper that includes search metadata alongside results."""
    keyword = serializers.CharField()
    result_count = serializers.IntegerField()
    suggestions = serializers.ListField(child=serializers.CharField(), required=False)
    filters = serializers.DictField(required=False)
    cache_ttl_seconds = serializers.IntegerField(required=False)
    pagination = serializers.DictField(required=False)
    results = ArticleFeedSerializer(many=True)
    universal_result_count = serializers.IntegerField(required=False)
    counts = serializers.DictField(required=False)
    sections = serializers.DictField(required=False)


class SearchLogAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = SearchLog
        fields = ['id', 'keyword', 'result_count', 'language', 'is_anonymized', 'user', 'created_at']
        read_only_fields = fields


class TrendingKeywordSerializer(serializers.Serializer):
    keyword = serializers.CharField()
    search_count = serializers.IntegerField()

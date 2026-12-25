from rest_framework import serializers


class UnifiedFeedItemSerializer(serializers.Serializer):
    id = serializers.CharField()
    type = serializers.ChoiceField(choices=('article', 'ugc', 'live'))
    title = serializers.CharField()
    summary = serializers.CharField(allow_blank=True)
    thumbnail_url = serializers.CharField(allow_blank=True)
    media_url = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField(allow_null=True)
    district = serializers.CharField(allow_blank=True)
    subdistrict = serializers.CharField(allow_blank=True)
    village = serializers.CharField(allow_blank=True)
    state = serializers.CharField(allow_blank=True)
    priority_score = serializers.IntegerField()
    source = serializers.CharField(allow_blank=True)
    trust_score = serializers.IntegerField()
    uploader = serializers.DictField(required=False)
    metadata = serializers.DictField()


class MostViewedFeedItemSerializer(UnifiedFeedItemSerializer):
    view_count = serializers.IntegerField(min_value=0)
    period_view_count = serializers.IntegerField(min_value=1)


class TopStoryFeedItemSerializer(UnifiedFeedItemSerializer):
    view_count = serializers.IntegerField(min_value=0)

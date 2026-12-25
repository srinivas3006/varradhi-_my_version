from rest_framework import serializers

from .models import AnalyticsEvent


class AnalyticsEventIngestSerializer(serializers.Serializer):
    event_id = serializers.UUIDField(required=False)
    event_type = serializers.ChoiceField(choices=AnalyticsEvent.EventType.choices)
    article_id = serializers.UUIDField(required=False)
    submission_id = serializers.UUIDField(required=False)
    notification_id = serializers.UUIDField(required=False)
    category_id = serializers.UUIDField(required=False)
    state_id = serializers.UUIDField(required=False)
    district_id = serializers.UUIDField(required=False)
    subdistrict_id = serializers.UUIDField(required=False)
    village_id = serializers.UUIDField(required=False)
    language = serializers.CharField(required=False, allow_blank=True, max_length=10)
    device_type = serializers.CharField(required=False, allow_blank=True, max_length=30)
    guest_id = serializers.CharField(required=False, allow_blank=True, max_length=128)
    session_id = serializers.CharField(required=False, allow_blank=True, max_length=128)
    dwell_seconds = serializers.IntegerField(required=False, min_value=0, max_value=86400, default=0)
    scroll_depth = serializers.IntegerField(required=False, min_value=0, max_value=100, default=0)
    metadata = serializers.DictField(required=False, default=dict)

    def validate(self, attrs):
        if attrs.get('article_id') and attrs.get('submission_id'):
            raise serializers.ValidationError('Send either article_id or submission_id, not both.')
        request = self.context.get('request')
        if not request or not getattr(request.user, 'is_authenticated', False):
            if not (attrs.get('guest_id') or attrs.get('session_id')):
                raise serializers.ValidationError({'guest_id': 'guest_id or session_id is required for anonymous analytics events.'})
        return attrs


class AnalyticsEventAcceptedSerializer(serializers.Serializer):
    status = serializers.CharField()
    accepted_count = serializers.IntegerField(required=False)


class AnalyticsEventBulkIngestSerializer(serializers.Serializer):
    events = AnalyticsEventIngestSerializer(many=True, allow_empty=False, max_length=100)


class EditorialOverviewSerializer(serializers.Serializer):
    period_days = serializers.IntegerField()
    total_events = serializers.IntegerField()
    article_opens = serializers.IntegerField()
    article_impressions = serializers.IntegerField()
    feed_refreshes = serializers.IntegerField()
    search_queries = serializers.IntegerField()
    notification_opens = serializers.IntegerField()
    notification_delivered = serializers.IntegerField()
    avg_scroll_depth = serializers.FloatField()
    total_dwell_seconds = serializers.IntegerField()


class AnalyticsDimensionRowSerializer(serializers.Serializer):
    id = serializers.CharField(allow_blank=True, allow_null=True)
    name = serializers.CharField(allow_blank=True)
    event_count = serializers.IntegerField()
    article_opens = serializers.IntegerField(required=False)
    article_impressions = serializers.IntegerField(required=False)
    shares = serializers.IntegerField(required=False)
    bookmarks = serializers.IntegerField(required=False)
    score = serializers.FloatField(required=False)


class NotificationAnalyticsRowSerializer(serializers.Serializer):
    notification_id = serializers.CharField()
    title = serializers.CharField()
    delivered = serializers.IntegerField()
    opened = serializers.IntegerField()
    dismissed = serializers.IntegerField()
    ctr = serializers.FloatField()


class FeedAnalyticsSerializer(serializers.Serializer):
    period_days = serializers.IntegerField()
    feed_refreshes = serializers.IntegerField()
    article_impressions = serializers.IntegerField()
    article_opens = serializers.IntegerField()
    ctr = serializers.FloatField()


class SearchAnalyticsSerializer(serializers.Serializer):
    period_days = serializers.IntegerField()
    total_queries = serializers.IntegerField()
    zero_result_queries = serializers.IntegerField()
    top_queries = serializers.ListField(child=serializers.DictField())


class RecommendationAnalyticsSerializer(serializers.Serializer):
    period_days = serializers.IntegerField()
    impressions = serializers.IntegerField()
    clicks = serializers.IntegerField()
    dwell_seconds = serializers.IntegerField()
    ctr = serializers.FloatField()


class RankingDebugRowSerializer(serializers.Serializer):
    article_id = serializers.CharField()
    title = serializers.CharField()
    score = serializers.FloatField()
    breakdown = serializers.DictField()


class RankingDebugSerializer(serializers.Serializer):
    user_id = serializers.CharField(allow_blank=True, allow_null=True)
    results = RankingDebugRowSerializer(many=True)


class TrendRowSerializer(serializers.Serializer):
    trend_type = serializers.CharField()
    window = serializers.CharField()
    object_id = serializers.CharField()
    object_label = serializers.CharField()
    score = serializers.FloatField()
    velocity = serializers.FloatField()
    acceleration = serializers.FloatField()
    event_count = serializers.IntegerField()
    state_id = serializers.CharField(allow_blank=True, required=False)
    district_id = serializers.CharField(allow_blank=True, required=False)
    subdistrict_id = serializers.CharField(allow_blank=True, required=False)
    village_id = serializers.CharField(allow_blank=True, required=False)
    category_id = serializers.CharField(allow_blank=True, required=False)
    metadata = serializers.DictField(required=False)

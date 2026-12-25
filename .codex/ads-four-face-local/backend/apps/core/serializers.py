from rest_framework import serializers

from apps.core.models import RetentionPolicy


class RetentionPolicyAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = RetentionPolicy
        fields = [
            'id',
            'live_video_retention_hours',
            'shorts_retention_days',
            'latest_video_retention_days',
            'trending_video_retention_days',
            'article_retention_days',
            'cleanup_interval_minutes',
            'enable_live_cleanup',
            'enable_video_cleanup',
            'enable_article_cleanup',
            'enable_cache_cleanup',
            'enable_db_optimization',
            'batch_delete_size',
            'dry_run_mode',
            'feed_cache_ttl_seconds',
            'shorts_cache_ttl_seconds',
            'cache_invalidation_frequency_minutes',
            'active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

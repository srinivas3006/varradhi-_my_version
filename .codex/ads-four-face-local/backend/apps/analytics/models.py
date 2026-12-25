"""
Analytics models.

DailyArticleStats: Denormalized daily snapshot per article.
Populated by Celery task nightly — NOT computed live.
This is the production pattern: precompute aggregates, never
run GROUP BY on millions of rows per admin dashboard load.

UserPreference: JSONB category weights — drives personalized feed ranking.
Updated when user interacts (reads, bookmarks, votes).
"""
import uuid
from django.db import models
from apps.core.mixins import TimeStampMixin


class DailyArticleStats(TimeStampMixin):
    """
    Nightly snapshot of article performance metrics.
    Admin analytics dashboard reads from this table — never raw events.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(
        'articles.Article',
        on_delete=models.CASCADE,
        related_name='daily_stats',
        db_index=True,
    )
    date = models.DateField(db_index=True)
    views = models.PositiveIntegerField(default=0)
    bookmarks_added = models.PositiveIntegerField(default=0)
    poll_votes = models.PositiveIntegerField(default=0)
    shares = models.PositiveIntegerField(default=0)    # Future: track share events

    class Meta:
        db_table = 'daily_article_stats'
        unique_together = [('article', 'date')]
        indexes = [
            models.Index(fields=['article', 'date']),
            models.Index(fields=['date', 'views']),
        ]

    def __str__(self):
        return f'{self.article_id} — {self.date} — {self.views} views'


class UserPreference(TimeStampMixin):
    """
    Per-user category interest weights.
    Drives personalized feed ranking in future v2.

    category_weights JSONB example:
    {
        "sports": 0.9,
        "technology": 0.7,
        "politics": 0.2
    }

    Weight increased when user: reads an article, bookmarks, votes on poll.
    Weight decayed over time (Celery task) to reflect changing interests.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='preference',
    )
    category_weights = models.JSONField(
        default=dict,
        help_text='{"sports": 0.9, "technology": 0.7}'
    )
    # Most recently engaged categories (fast access for feed ranking)
    top_categories = models.JSONField(
        default=list,
        help_text='["sports", "technology"] — ordered by weight'
    )

    class Meta:
        db_table = 'user_preferences'

    def __str__(self):
        return f'Preferences for {self.user_id}'

    def update_weight(self, category_slug: str, delta: float = 0.1):
        """
        Increment weight for a category.
        Called whenever user engages with content in that category.
        Caps at 1.0.
        """
        weights = self.category_weights
        current = weights.get(category_slug, 0.0)
        weights[category_slug] = min(round(current + delta, 3), 1.0)
        self.category_weights = weights
        # Rebuild top_categories sorted by weight
        self.top_categories = sorted(
            weights.keys(),
            key=lambda k: weights[k],
            reverse=True,
        )[:10]
        self.save(update_fields=['category_weights', 'top_categories', 'updated_at'])

class AnalyticsEvent(TimeStampMixin):
    class EventType(models.TextChoices):
        ARTICLE_IMPRESSION = 'article_impression', 'Article Impression'
        ARTICLE_OPEN = 'article_open', 'Article Open'
        SCROLL_DEPTH = 'scroll_depth', 'Scroll Depth'
        READ_COMPLETION = 'read_completion', 'Read Completion'
        BOOKMARK = 'bookmark', 'Bookmark'
        SHARE = 'share', 'Share'
        REACTION = 'reaction', 'Reaction'
        COMMENT_CREATED = 'comment_created', 'Comment Created'
        COMMENT_PUBLISHED = 'comment_published', 'Comment Published'
        COMMENT_DELETED = 'comment_deleted', 'Comment Deleted'
        COMMENT_REPORTED = 'comment_reported', 'Comment Reported'
        COMMENT_REPLY_CREATED = 'comment_reply_created', 'Comment Reply Created'
        NOTIFICATION_DELIVERED = 'notification_delivered', 'Notification Delivered'
        NOTIFICATION_OPENED = 'notification_opened', 'Notification Opened'
        NOTIFICATION_DISMISSED = 'notification_dismissed', 'Notification Dismissed'
        SEARCH_QUERY = 'search_query', 'Search Query'
        FEED_REFRESH = 'feed_refresh', 'Feed Refresh'
        RECOMMENDATION_IMPRESSION = 'recommendation_impression', 'Recommendation Impression'
        RECOMMENDATION_CLICK = 'recommendation_click', 'Recommendation Click'
        RECOMMENDATION_DWELL = 'recommendation_dwell', 'Recommendation Dwell'
        AD_IMPRESSION = 'ad_impression', 'Ad Impression'
        AD_VIEWABILITY = 'ad_viewability', 'Ad Viewability'
        AD_CLICK = 'ad_click', 'Ad Click'
        AD_DISMISS = 'ad_dismiss', 'Ad Dismiss'
        AD_SKIP = 'ad_skip', 'Ad Skip'
        AD_HIDE = 'ad_hide', 'Ad Hide'
        VIDEO_START = 'video_start', 'Video Start'
        VIDEO_PROGRESS = 'video_progress', 'Video Progress'
        VIDEO_COMPLETE = 'video_complete', 'Video Complete'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(max_length=40, choices=EventType.choices, db_index=True)
    ingestion_id = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    profile_processed_at = models.DateTimeField(null=True, blank=True, editable=False)
    occurred_at = models.DateTimeField(db_index=True)
    user = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events', db_index=True)
    guest_hash = models.CharField(max_length=64, blank=True, db_index=True)
    session_id = models.CharField(max_length=128, blank=True, db_index=True)
    article = models.ForeignKey('articles.Article', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events', db_index=True)
    submission = models.ForeignKey(
        'ugc.UserNewsSubmission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='analytics_events',
        db_index=True,
    )
    notification = models.ForeignKey('notifications.Notification', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events', db_index=True)
    category = models.ForeignKey('categories.Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events', db_index=True)
    state = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events')
    district = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events')
    subdistrict = models.ForeignKey('locations.Subdistrict', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events')
    village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_events')
    language = models.CharField(max_length=10, blank=True, db_index=True)
    device_type = models.CharField(max_length=30, blank=True, db_index=True)
    dwell_seconds = models.PositiveIntegerField(default=0)
    scroll_depth = models.PositiveSmallIntegerField(default=0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'analytics_events'
        ordering = ['-occurred_at']
        indexes = [
            models.Index(fields=['event_type', 'occurred_at']),
            models.Index(fields=['article', 'event_type', 'occurred_at']),
            models.Index(fields=['submission', 'event_type', 'occurred_at']),
            models.Index(fields=['notification', 'event_type', 'occurred_at']),
            models.Index(fields=['state', 'district', 'occurred_at']),
            models.Index(fields=['district', 'village', 'occurred_at']),
            models.Index(fields=['category', 'event_type', 'occurred_at']),
            models.Index(fields=['language', 'occurred_at']),
        ]

    def __str__(self):
        return f'{self.event_type} @ {self.occurred_at}'


class AnalyticsAggregate(TimeStampMixin):
    class PeriodType(models.TextChoices):
        HOUR = 'hour', 'Hour'
        DAY = 'day', 'Day'
        WEEK = 'week', 'Week'
        MONTH = 'month', 'Month'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    period_type = models.CharField(max_length=10, choices=PeriodType.choices, db_index=True)
    period_start = models.DateTimeField(db_index=True)
    event_type = models.CharField(max_length=40, choices=AnalyticsEvent.EventType.choices, db_index=True)
    state = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_aggregates')
    district = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_aggregates')
    subdistrict = models.ForeignKey('locations.Subdistrict', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_aggregates')
    village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_aggregates')
    category = models.ForeignKey('categories.Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='analytics_aggregates')
    language = models.CharField(max_length=10, blank=True, db_index=True)
    event_count = models.PositiveIntegerField(default=0)
    unique_users = models.PositiveIntegerField(default=0)
    unique_guests = models.PositiveIntegerField(default=0)
    total_dwell_seconds = models.PositiveIntegerField(default=0)
    total_scroll_depth = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'analytics_aggregates'
        indexes = [
            models.Index(fields=['period_type', 'period_start', 'event_type']),
            models.Index(fields=['period_type', 'period_start', 'state', 'district']),
            models.Index(fields=['period_type', 'period_start', 'village']),
            models.Index(fields=['period_type', 'period_start', 'category']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['period_type', 'period_start', 'event_type', 'state', 'district', 'subdistrict', 'village', 'category', 'language'],
                name='uniq_analytics_aggregate_dimension',
            ),
        ]

    def __str__(self):
        return f'{self.period_type}:{self.period_start}:{self.event_type}:{self.event_count}'


class UserInterestProfile(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField('accounts.User', on_delete=models.CASCADE, null=True, blank=True, related_name='interest_profile')
    guest_hash = models.CharField(max_length=64, blank=True, db_index=True)
    category_weights = models.JSONField(default=dict, blank=True)
    location_weights = models.JSONField(default=dict, blank=True)
    language_weights = models.JSONField(default=dict, blank=True)
    time_of_day_weights = models.JSONField(default=dict, blank=True)
    search_terms = models.JSONField(default=dict, blank=True)
    notification_weights = models.JSONField(default=dict, blank=True)
    total_events = models.PositiveIntegerField(default=0)
    last_event_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = 'user_interest_profiles'
        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['guest_hash']),
            models.Index(fields=['last_event_at']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['user'], condition=models.Q(user__isnull=False), name='uniq_interest_profile_user'),
            models.UniqueConstraint(fields=['guest_hash'], condition=~models.Q(guest_hash=''), name='uniq_interest_profile_guest_hash'),
        ]

    def __str__(self):
        return f'InterestProfile user={self.user_id or "guest"}'


class TrendSnapshot(TimeStampMixin):
    class Window(models.TextChoices):
        FIVE_MINUTES = '5m', '5 minutes'
        FIFTEEN_MINUTES = '15m', '15 minutes'
        THIRTY_MINUTES = '30m', '30 minutes'
        ONE_HOUR = '1h', '1 hour'
        SIX_HOURS = '6h', '6 hours'
        TWENTY_FOUR_HOURS = '24h', '24 hours'
        SEVEN_DAYS = '7d', '7 days'

    class TrendType(models.TextChoices):
        STORY = 'story', 'Story'
        CATEGORY = 'category', 'Category'
        LOCATION = 'location', 'Location'
        SEARCH = 'search', 'Search'
        AUTHOR = 'author', 'Author'
        TOPIC = 'topic', 'Topic'
        BREAKING_CANDIDATE = 'breaking_candidate', 'Breaking Candidate'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    window = models.CharField(max_length=5, choices=Window.choices, db_index=True)
    trend_type = models.CharField(max_length=30, choices=TrendType.choices, db_index=True)
    object_id = models.CharField(max_length=64, blank=True, db_index=True)
    object_label = models.CharField(max_length=250, blank=True)
    score = models.FloatField(default=0.0, db_index=True)
    velocity = models.FloatField(default=0.0)
    acceleration = models.FloatField(default=0.0)
    event_count = models.PositiveIntegerField(default=0)
    state = models.ForeignKey('locations.State', on_delete=models.SET_NULL, null=True, blank=True, related_name='trend_snapshots')
    district = models.ForeignKey('locations.District', on_delete=models.SET_NULL, null=True, blank=True, related_name='trend_snapshots')
    subdistrict = models.ForeignKey('locations.Subdistrict', on_delete=models.SET_NULL, null=True, blank=True, related_name='trend_snapshots')
    village = models.ForeignKey('locations.Village', on_delete=models.SET_NULL, null=True, blank=True, related_name='trend_snapshots')
    category = models.ForeignKey('categories.Category', on_delete=models.SET_NULL, null=True, blank=True, related_name='trend_snapshots')
    metadata = models.JSONField(default=dict, blank=True)
    computed_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = 'trend_snapshots'
        ordering = ['-computed_at', '-score']
        indexes = [
            models.Index(fields=['window', 'trend_type', '-score']),
            models.Index(fields=['trend_type', 'computed_at']),
            models.Index(fields=['state', 'district', 'window', 'trend_type']),
            models.Index(fields=['category', 'window', 'trend_type']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['window', 'trend_type', 'object_id', 'computed_at'], name='uniq_trend_snapshot_object_window_time'),
        ]

    def __str__(self):
        return f'{self.trend_type}:{self.window}:{self.object_label}:{self.score}'

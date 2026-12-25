"""
Notification system backed by Firebase FCM.

Design decisions:

1. NotificationTemplate: Reusable templates so admins don't retype
   the same messages. Breaking news template, scheduled digest, etc.

2. Notification: The dispatch record. One notification can target
   ALL users, a SEGMENT (list of user IDs), or a SINGLE user.
   We store target_type + target_data JSONB so we never need
   a separate NotificationRecipient table for broadcast sends.

3. NotificationLog: Individual delivery receipt per device.
   Created asynchronously by the Celery worker AFTER FCM responds.
   Gives admin visibility into delivery success/failure per device.

4. Why async (Celery) and not sync:
   FCM fan-out to 100k devices cannot happen in a request/response cycle.
   A broadcast to 100k users → 100k FCM API calls → could take minutes.
   Celery worker handles this in background. API returns immediately.
"""
import uuid
from django.db import models
from django.contrib.postgres.fields import ArrayField
from django.utils import timezone
from apps.core.mixins import TimeStampMixin


class Notification(TimeStampMixin):
    class NotificationType(models.TextChoices):
        BREAKING = 'breaking', 'Breaking News'
        LOCAL = 'local', 'Local News'
        ALERT = 'alert', 'Important Alert'
        FESTIVAL = 'festival', 'Festival Greeting'
        PROMOTION = 'promotion', 'Promotional Update'

    class TargetType(models.TextChoices):
        ALL = 'all', 'All Users'
        SEGMENT = 'segment', 'User Segment'
        SINGLE = 'single', 'Single User'

    class StatusChoice(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'
        PARTIAL = 'partial', 'Partially Sent'
        CANCELLED = 'cancelled', 'Cancelled'
        NO_RECIPIENTS = 'no_recipients', 'No Eligible Recipients'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # ── Content ───────────────────────────────────────────────────────────────
    title = models.CharField(max_length=200)
    body = models.TextField(max_length=500)
    image_url = models.URLField(max_length=500, blank=True)
    notification_type = models.CharField(
        max_length=20,
        choices=NotificationType.choices,
        default=NotificationType.ALERT,
        db_index=True,
    )
    event_type = models.CharField(
        max_length=40,
        blank=True,
        default='',
        db_default='',
        db_index=True,
        help_text='Client navigation event, for example ugc_approved or citizen_news.',
    )

    # Deep link: article://{slug} or screen://bookmarks etc.
    deep_link = models.CharField(
        max_length=500,
        blank=True,
        help_text='e.g. article://ipl-final-2025 — handled by Flutter app router.'
    )

    # ── Targeting ─────────────────────────────────────────────────────────────
    target_type = models.CharField(
        max_length=20,
        choices=TargetType.choices,
        default=TargetType.ALL,
        db_index=True,
    )
    # For SEGMENT: list of user UUIDs as strings
    # For SINGLE: {"user_id": "uuid"}
    # For ALL: {}
    target_data = models.JSONField(
        default=dict,
        blank=True,
        help_text='{"user_ids": ["uuid1", "uuid2"]} for segment targeting.'
    )

    # ── Scheduling ────────────────────────────────────────────────────────────
    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text='If set, Celery Beat sends at this time. NULL = send immediately.'
    )

    # ── Dispatch tracking ─────────────────────────────────────────────────────
    status = models.CharField(
        max_length=20,
        choices=StatusChoice.choices,
        default=StatusChoice.PENDING,
        db_index=True,
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    total_sent = models.PositiveIntegerField(default=0)
    total_failed = models.PositiveIntegerField(default=0)

    # FCM batch message ID for debugging
    fcm_message_id = models.CharField(max_length=500, blank=True)
    event_key = models.CharField(max_length=160, null=True, blank=True, unique=True)
    content_type = models.CharField(max_length=20, blank=True)
    content_id = models.UUIDField(null=True, blank=True)
    content_slug = models.CharField(max_length=520, blank=True)
    content_language = models.CharField(max_length=10, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    recipients_built = models.BooleanField(default=False)
    recipient_cursor = models.JSONField(default=dict, blank=True)

    # Who created this notification
    created_by = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_notifications',
    )

    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'scheduled_at']),
            models.Index(fields=['target_type', 'status']),
        ]

    def __str__(self):
        return f'{self.title} [{self.status}] → {self.target_type}'


class NotificationLog(TimeStampMixin):
    """
    Per-device delivery receipt.
    Written by Celery worker after each FCM batch response.
    """

    class DeliveryStatus(models.TextChoices):
        SUCCESS = 'success', 'Delivered'
        FAILED = 'failed', 'Failed'
        INVALID_TOKEN = 'invalid_token', 'Invalid Token'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name='logs',
        db_index=True,
    )
    device_session = models.ForeignKey(
        'accounts.DeviceSession',
        on_delete=models.SET_NULL,
        null=True,
        related_name='notification_logs',
    )
    fcm_token = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=DeliveryStatus.choices,
        db_index=True,
    )
    error_code = models.CharField(max_length=200, blank=True)
    error_message = models.TextField(blank=True)

    class Meta:
        db_table = 'notification_logs'
        indexes = [
            models.Index(fields=['notification', 'status']),
            models.Index(fields=['fcm_token']),
        ]


class GuestDeviceSession(TimeStampMixin):
    """
    Push token for app installs that have not logged in yet.

    Authenticated users keep using accounts.DeviceSession. This table lets
    broadcast and location-targeted notifications also reach guest APK users.
    """

    class DeviceType(models.TextChoices):
        IOS = 'ios', 'iOS'
        ANDROID = 'android', 'Android'
        WEB = 'web', 'Web'
        UNKNOWN = 'unknown', 'Unknown'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device_id = models.CharField(max_length=255, unique=True, db_index=True)
    device_name = models.CharField(max_length=200, blank=True)
    device_type = models.CharField(
        max_length=20,
        choices=DeviceType.choices,
        default=DeviceType.UNKNOWN,
    )
    app_version = models.CharField(max_length=50, blank=True)
    fcm_token = models.TextField(blank=True, db_index=True)
    secret_hash = models.CharField(max_length=128, blank=True)
    owner = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='push_installations')
    preferences = models.JSONField(default=dict, blank=True)

    location_city = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    location_state = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    location_country = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    location_district = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    location_village = models.CharField(max_length=150, blank=True, null=True, db_index=True)
    location_subdistrict = models.CharField(max_length=150, blank=True, null=True, db_index=True)

    canonical_state = models.ForeignKey(
        'locations.State',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='guest_notification_devices',
    )
    canonical_district = models.ForeignKey(
        'locations.District',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='guest_notification_devices',
    )
    canonical_subdistrict = models.ForeignKey(
        'locations.Subdistrict',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='guest_notification_devices',
    )
    canonical_village = models.ForeignKey(
        'locations.Village',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='guest_notification_devices',
    )

    is_active = models.BooleanField(default=True, db_index=True)
    last_seen_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = 'guest_device_sessions'
        indexes = [
            models.Index(fields=['is_active', 'last_seen_at']),
            models.Index(fields=['location_state', 'location_district']),
            models.Index(fields=['location_village']),
            models.Index(fields=['canonical_state']),
            models.Index(fields=['canonical_district']),
            models.Index(fields=['canonical_subdistrict']),
            models.Index(fields=['canonical_village']),
        ]

    def __str__(self):
        return f'Guest device {self.device_id} ({self.device_type})'


class UserNotification(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='user_notifications',
    )
    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name='user_notifications',
    )
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'user_notifications'
        unique_together = [('user', 'notification')]
        ordering = ['-notification__created_at']
        indexes = [
            models.Index(fields=['user', 'is_read']),
            models.Index(fields=['user', 'created_at']),
        ]

    def mark_read(self):
        if not self.is_read:
            from django.utils import timezone
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at', 'updated_at'])


class NotificationPreference(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField('accounts.User', on_delete=models.CASCADE, related_name='notification_preference')
    enabled = models.BooleanField(default=True, db_index=True)
    content_language = models.CharField(max_length=10, blank=True)
    articles = models.BooleanField(default=True)
    posters = models.BooleanField(default=True)
    quotes = models.BooleanField(default=True)
    ugc = models.BooleanField(default=True)
    breaking_news = models.BooleanField(default=True)
    live_news = models.BooleanField(default=True)
    local_news = models.BooleanField(default=True)
    sports = models.BooleanField(default=True)
    politics = models.BooleanField(default=True)
    entertainment = models.BooleanField(default=True)
    business = models.BooleanField(default=True)
    quiet_hours_start = models.TimeField(null=True, blank=True)
    quiet_hours_end = models.TimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, default='Asia/Kolkata')
    max_per_hour = models.PositiveSmallIntegerField(null=True, blank=True, default=None)
    max_per_day = models.PositiveSmallIntegerField(null=True, blank=True, default=None)
    snoozed_until = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = 'notification_preferences'
        indexes = [
            models.Index(fields=['user', 'enabled']),
            models.Index(fields=['snoozed_until']),
        ]

    def __str__(self):
        return f'NotificationPreference({self.user_id})'


class NotificationSubscription(TimeStampMixin):
    class SubscriptionType(models.TextChoices):
        LOCATION = 'location', 'Location'
        CATEGORY = 'category', 'Category'
        BREAKING = 'breaking', 'Breaking Only'
        LIVE = 'live', 'Live Only'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey('accounts.User', on_delete=models.CASCADE, related_name='notification_subscriptions')
    subscription_type = models.CharField(max_length=20, choices=SubscriptionType.choices, default=SubscriptionType.LOCATION, db_index=True)
    state = models.ForeignKey('locations.State', on_delete=models.CASCADE, null=True, blank=True, related_name='notification_subscribers')
    district = models.ForeignKey('locations.District', on_delete=models.CASCADE, null=True, blank=True, related_name='notification_subscribers')
    subdistrict = models.ForeignKey('locations.Subdistrict', on_delete=models.CASCADE, null=True, blank=True, related_name='notification_subscribers')
    village = models.ForeignKey('locations.Village', on_delete=models.CASCADE, null=True, blank=True, related_name='notification_subscribers')
    category = models.ForeignKey('categories.Category', on_delete=models.CASCADE, null=True, blank=True, related_name='notification_subscribers')
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'notification_subscriptions'
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['user', 'is_active', 'subscription_type']),
            models.Index(fields=['state', 'is_active']),
            models.Index(fields=['district', 'is_active']),
            models.Index(fields=['subdistrict', 'is_active']),
            models.Index(fields=['village', 'is_active']),
            models.Index(fields=['category', 'is_active']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['user', 'state', 'subscription_type'], condition=models.Q(state__isnull=False), name='uniq_notif_sub_user_state'),
            models.UniqueConstraint(fields=['user', 'district', 'subscription_type'], condition=models.Q(district__isnull=False), name='uniq_notif_sub_user_district'),
            models.UniqueConstraint(fields=['user', 'subdistrict', 'subscription_type'], condition=models.Q(subdistrict__isnull=False), name='uniq_notif_sub_user_subdistrict'),
            models.UniqueConstraint(fields=['user', 'village', 'subscription_type'], condition=models.Q(village__isnull=False), name='uniq_notif_sub_user_village'),
            models.UniqueConstraint(fields=['user', 'category', 'subscription_type'], condition=models.Q(category__isnull=False), name='uniq_notif_sub_user_category'),
            models.UniqueConstraint(
                fields=['user', 'subscription_type'],
                condition=models.Q(
                    state__isnull=True,
                    district__isnull=True,
                    subdistrict__isnull=True,
                    village__isnull=True,
                    category__isnull=True,
                ),
                name='uniq_notif_sub_user_global_type',
            ),
        ]

    @property
    def target_type(self) -> str:
        if self.village_id:
            return 'village'
        if self.subdistrict_id:
            return 'subdistrict'
        if self.district_id:
            return 'district'
        if self.state_id:
            return 'state'
        if self.category_id:
            return 'category'
        return self.subscription_type

    @property
    def target_name(self) -> str:
        obj = self.village or self.subdistrict or self.district or self.state or self.category
        return getattr(obj, 'name_en', None) or getattr(obj, 'name', '') or ''

    def __str__(self):
        return f'{self.user_id}:{self.subscription_type}:{self.target_type}:{self.target_name}'


class NotificationDelivery(TimeStampMixin):
    """Durable recipient state; success means provider acceptance, not receipt."""
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PROCESSING = 'processing', 'Processing'
        SUCCESS = 'success', 'Provider accepted'
        FAILED = 'failed', 'Failed'
        INVALID = 'invalid_token', 'Invalid token'
        SKIPPED = 'skipped', 'Skipped'
        UNKNOWN = 'unknown', 'Outcome unknown'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name='deliveries')
    token_hash = models.CharField(max_length=64)
    fcm_token = models.TextField()
    user = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL)
    device_session = models.ForeignKey('accounts.DeviceSession', null=True, blank=True, on_delete=models.SET_NULL)
    guest_device = models.ForeignKey(GuestDeviceSession, null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    error_code = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['notification', 'token_hash'], name='unique_notification_recipient')]
        indexes = [models.Index(fields=['notification', 'status']), models.Index(fields=['user', 'created_at'])]

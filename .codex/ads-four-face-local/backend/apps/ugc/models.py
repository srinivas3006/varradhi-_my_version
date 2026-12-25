import uuid

from django.conf import settings
from django.db import models, transaction

from apps.core.mixins import TimeStampMixin


class UserOTP(TimeStampMixin):
    class Purpose(models.TextChoices):
        UGC_SUBMISSION = 'ugc_submission', 'UGC Submission'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mobile = models.CharField(max_length=20, db_index=True)
    otp_code = models.CharField(max_length=128)
    purpose = models.CharField(
        max_length=50,
        choices=Purpose.choices,
        default=Purpose.UGC_SUBMISSION,
    )
    verified = models.BooleanField(default=False)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = 'ugc_user_otps'
        indexes = [
            models.Index(fields=['mobile']),
            models.Index(fields=['created_at'], name='ugc_user_ot_created_1d2f7a_idx'),
            models.Index(fields=['expires_at']),
            models.Index(fields=['mobile', 'purpose', 'verified']),
            models.Index(fields=['mobile', 'purpose', 'created_at'], name='ugc_user_ot_mobile_99ebc8_idx'),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.mobile} ({self.purpose})'


class OTPDelivery(TimeStampMixin):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        PROCESSING = 'PROCESSING', 'Processing'
        SENT = 'SENT', 'Sent'
        DELIVERED = 'DELIVERED', 'Delivered'
        FAILED = 'FAILED', 'Failed'
        EXPIRED = 'EXPIRED', 'Expired'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    otp = models.ForeignKey(UserOTP, on_delete=models.CASCADE, related_name='deliveries')
    mobile = models.CharField(max_length=20, db_index=True)
    provider = models.CharField(max_length=50, db_index=True)
    provider_message_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    failure_reason = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ugc_otp_deliveries'
        indexes = [
            models.Index(fields=['otp', 'provider'], name='ugc_otp_del_otp_id_5b1546_idx'),
            models.Index(fields=['mobile', 'provider', 'created_at'], name='ugc_otp_del_mobile_467ff3_idx'),
            models.Index(fields=['provider', 'status'], name='ugc_otp_del_provide_a24889_idx'),
            models.Index(fields=['status', 'created_at'], name='ugc_otp_del_status_e20a9d_idx'),
        ]
        constraints = [
            models.UniqueConstraint(fields=['otp', 'provider'], name='uniq_otp_delivery_provider'),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.mobile} via {self.provider} ({self.status})'


class UserNewsSubmission(TimeStampMixin):
    @transaction.atomic
    def save(self, *args, **kwargs):
        return super().save(*args, **kwargs)

    class ContentType(models.TextChoices):
        TEXT = 'TEXT', 'Text'
        IMAGE = 'IMAGE', 'Image'
        VIDEO = 'VIDEO', 'Video'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        PENDING_REVIEW = 'PENDING_REVIEW', 'Pending Review'
        UNDER_REVIEW = 'UNDER_REVIEW', 'Under Review'
        APPROVED = 'APPROVED', 'Approved'
        UNPUBLISHED = 'UNPUBLISHED', 'Unpublished'
        REJECTED = 'REJECTED', 'Rejected'
        FLAGGED = 'FLAGGED', 'Flagged'

    class MediaType(models.TextChoices):
        IMAGE = 'IMAGE', 'Image'
        VIDEO = 'VIDEO', 'Video'
        SHORT_VIDEO = 'SHORT_VIDEO', 'Short Video'

    class UploadStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        PROCESSING = 'PROCESSING', 'Processing'
        READY = 'READY', 'Ready'
        FAILED = 'FAILED', 'Failed'

    class ValidationStatus(models.TextChoices):
        VALID = 'VALID', 'Valid'
        INVALID = 'INVALID', 'Invalid'
        REVIEW_REQUIRED = 'REVIEW_REQUIRED', 'Review Required'

    class SourceType(models.TextChoices):
        USER_UPLOAD = 'USER_UPLOAD', 'User Upload'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ugc_submissions',
    )
    mobile = models.CharField(max_length=20, db_index=True)
    title = models.CharField(max_length=255)
    description = models.TextField()
    is_top_story = models.BooleanField(default=False, db_index=True)
    top_story_priority = models.PositiveSmallIntegerField(default=0)
    top_story_expires_at = models.DateTimeField(null=True, blank=True)
    category = models.CharField(max_length=100, blank=True)
    language = models.CharField(max_length=10, default='te', db_index=True)
    content_type = models.CharField(max_length=10, choices=ContentType.choices)
    media_url = models.URLField(max_length=1000, blank=True)
    thumbnail_url = models.URLField(max_length=1000, blank=True)
    media_type = models.CharField(max_length=20, choices=MediaType.choices, blank=True)
    media_metadata = models.JSONField(default=dict, blank=True)
    original_media_url = models.URLField(max_length=1000, blank=True)
    branded_media_url = models.URLField(max_length=1000, blank=True)
    branded_media_metadata = models.JSONField(default=dict, blank=True)
    branded_at = models.DateTimeField(null=True, blank=True)
    branded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='branded_ugc_submissions',
    )
    upload_status = models.CharField(
        max_length=20,
        choices=UploadStatus.choices,
        default=UploadStatus.PENDING,
        db_index=True,
    )
    validation_status = models.CharField(
        max_length=20,
        choices=ValidationStatus.choices,
        default=ValidationStatus.REVIEW_REQUIRED,
        db_index=True,
    )
    location_lat = models.DecimalField(max_digits=9, decimal_places=6)
    location_lon = models.DecimalField(max_digits=9, decimal_places=6)
    village = models.CharField(max_length=150, blank=True)
    subdistrict = models.CharField(max_length=150, blank=True)
    district = models.CharField(max_length=150, blank=True, db_index=True)
    state = models.CharField(max_length=150, blank=True, db_index=True)
    canonical_state = models.ForeignKey(
        'locations.State',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ugc_submissions',
        help_text='Canonical state reference. Legacy text fields remain the API/feed contract.',
    )
    canonical_district = models.ForeignKey(
        'locations.District',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ugc_submissions',
        help_text='Canonical district reference for hyperlocal matching.',
    )
    canonical_subdistrict = models.ForeignKey(
        'locations.Subdistrict',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ugc_submissions',
        help_text='Canonical subdistrict/mandal reference for hyperlocal matching.',
    )
    canonical_village = models.ForeignKey(
        'locations.Village',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ugc_submissions',
        help_text='Most specific canonical village/locality reference when available.',
    )
    country = models.CharField(max_length=150, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    source_type = models.CharField(
        max_length=30,
        choices=SourceType.choices,
        default=SourceType.USER_UPLOAD,
    )
    admin_notes = models.TextField(blank=True)
    mobile_verified = models.BooleanField(default=False)
    duplicate_score = models.DecimalField(max_digits=4, decimal_places=3, default=0)
    duplicate_matches = models.JSONField(default=list, blank=True)
    duplicate_flagged = models.BooleanField(default=False, db_index=True)
    like_count = models.PositiveIntegerField(default=0)
    dislike_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'ugc_user_news_submissions'
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['created_at']),
            models.Index(fields=['district']),
            models.Index(fields=['state']),
            models.Index(fields=['mobile']),
            models.Index(fields=['upload_status']),
            models.Index(fields=['validation_status']),
            models.Index(fields=['duplicate_flagged']),
            models.Index(fields=['village']),
            models.Index(fields=['subdistrict']),
            models.Index(fields=['canonical_state']),
            models.Index(fields=['canonical_district']),
            models.Index(fields=['canonical_subdistrict']),
            models.Index(fields=['canonical_village']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class UserNewsSubmissionMedia(TimeStampMixin):
    """Ordered media gallery for a UGC submission.

    `UserNewsSubmission.media_url` remains the primary/backward-compatible
    field. New APK builds can render this related collection as a swipe gallery.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(
        UserNewsSubmission,
        on_delete=models.CASCADE,
        related_name='media_items',
        db_index=True,
    )
    media_type = models.CharField(max_length=20, choices=UserNewsSubmission.MediaType.choices, db_index=True)
    media_url = models.URLField(max_length=1000)
    thumbnail_url = models.URLField(max_length=1000, blank=True)
    original_media_url = models.URLField(max_length=1000, blank=True)
    branded_media_url = models.URLField(max_length=1000, blank=True)
    media_metadata = models.JSONField(default=dict, blank=True)
    upload_status = models.CharField(
        max_length=20,
        choices=UserNewsSubmission.UploadStatus.choices,
        default=UserNewsSubmission.UploadStatus.READY,
        db_index=True,
    )
    validation_status = models.CharField(
        max_length=20,
        choices=UserNewsSubmission.ValidationStatus.choices,
        default=UserNewsSubmission.ValidationStatus.VALID,
        db_index=True,
    )
    sort_order = models.PositiveSmallIntegerField(default=0, db_index=True)
    is_primary = models.BooleanField(default=False, db_index=True)

    class Meta:
        db_table = 'ugc_submission_media'
        ordering = ['sort_order', 'created_at', 'id']
        indexes = [
            models.Index(fields=['submission', 'sort_order'], name='ugc_submiss_submiss_e3f595_idx'),
            models.Index(fields=['submission', 'is_primary'], name='ugc_submiss_submiss_973703_idx'),
            models.Index(fields=['media_type'], name='ugc_submiss_media_t_d075cd_idx'),
            models.Index(fields=['upload_status'], name='ugc_submiss_upload__6dc3b9_idx'),
        ]

    def __str__(self):
        return f'{self.submission_id}: {self.media_type} #{self.sort_order}'


class ModerationLog(models.Model):
    class Action(models.TextChoices):
        SUBMIT_FOR_REVIEW = 'SUBMIT_FOR_REVIEW', 'Submit for Review'
        APPROVE = 'APPROVE', 'Approve'
        REJECT = 'REJECT', 'Reject'
        FLAG = 'FLAG', 'Flag'
        BLOCK_UPLOADER = 'BLOCK_UPLOADER', 'Block Uploader'
        UNBLOCK_UPLOADER = 'UNBLOCK_UPLOADER', 'Unblock Uploader'
        INCREASE_TRUST = 'INCREASE_TRUST', 'Increase Trust'
        DECREASE_TRUST = 'DECREASE_TRUST', 'Decrease Trust'
        REMOVE_MEDIA = 'REMOVE_MEDIA', 'Remove Media'
        REPLACE_MEDIA = 'REPLACE_MEDIA', 'Replace Media'
        EDIT = 'EDIT', 'Edit'
        UNPUBLISH = 'UNPUBLISH', 'Unpublish'
        REPUBLISH = 'REPUBLISH', 'Republish'
        REOPEN = 'REOPEN', 'Reopen'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(
        UserNewsSubmission,
        on_delete=models.CASCADE,
        related_name='moderation_logs',
    )
    admin_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ugc_moderation_logs',
    )
    action = models.CharField(max_length=30, choices=Action.choices)
    old_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=20)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'ugc_moderation_logs'
        indexes = [
            models.Index(fields=['submission', 'created_at']),
            models.Index(fields=['action']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.action}: {self.submission_id}'


class UGCUserProfile(TimeStampMixin):
    class ReporterLevel(models.TextChoices):
        NEW_USER = 'NEW_USER', 'New User'
        VERIFIED_USER = 'VERIFIED_USER', 'Verified User'
        TRUSTED_REPORTER = 'TRUSTED_REPORTER', 'Trusted Reporter'
        ADMIN_REPORTER = 'ADMIN_REPORTER', 'Admin Reporter'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ugc_profile',
    )
    mobile_verified_at = models.DateTimeField(null=True, blank=True)
    verified_mobile = models.CharField(max_length=20, blank=True, db_index=True)
    trust_score = models.IntegerField(default=0)
    reporter_level = models.CharField(
        max_length=30,
        choices=ReporterLevel.choices,
        default=ReporterLevel.NEW_USER,
        db_index=True,
    )
    is_blocked_uploader = models.BooleanField(default=False, db_index=True)
    daily_upload_count = models.PositiveIntegerField(default=0)
    last_upload_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ugc_user_profiles'
        indexes = [
            models.Index(fields=['reporter_level']),
            models.Index(fields=['is_blocked_uploader']),
        ]

    def __str__(self):
        return f'{self.user_id}: {self.reporter_level}'


class SubmissionReport(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        REVIEWED = 'REVIEWED', 'Reviewed'
        DISMISSED = 'DISMISSED', 'Dismissed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(
        UserNewsSubmission,
        on_delete=models.CASCADE,
        related_name='reports',
    )
    reporter_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ugc_reports',
        null=True,
        blank=True,
    )
    guest_actor_hash = models.CharField(max_length=64, blank=True, db_index=True)
    reason = models.CharField(max_length=100)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'ugc_submission_reports'
        constraints = [
            models.CheckConstraint(
                check=(
                    (models.Q(reporter_user__isnull=False) & models.Q(guest_actor_hash=''))
                    | (models.Q(reporter_user__isnull=True) & ~models.Q(guest_actor_hash=''))
                ),
                name='ugc_report_exactly_one_actor',
            ),
            models.UniqueConstraint(
                fields=['submission', 'reporter_user'],
                condition=models.Q(reporter_user__isnull=False),
                name='uniq_ugc_submission_reporter',
            ),
            models.UniqueConstraint(
                fields=['submission', 'guest_actor_hash'],
                condition=~models.Q(guest_actor_hash=''),
                name='uniq_ugc_submission_report_guest',
            ),
        ]
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['created_at']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        actor = self.reporter_user_id or self.guest_actor_hash[:12]
        return f'{self.reason}: {self.submission_id}:{actor}'


class UGCReaction(TimeStampMixin):
    class ReactionType(models.TextChoices):
        LIKE = 'like', 'Like'
        DISLIKE = 'dislike', 'Dislike'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(
        UserNewsSubmission,
        on_delete=models.CASCADE,
        related_name='reactions',
        db_index=True,
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ugc_reactions',
        null=True,
        blank=True,
        db_index=True,
    )
    guest_actor_hash = models.CharField(max_length=64, blank=True, db_index=True)
    reaction_type = models.CharField(max_length=10, choices=ReactionType.choices, db_index=True)

    class Meta:
        db_table = 'ugc_reactions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['submission', 'reaction_type']),
            models.Index(fields=['submission', 'created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                check=(
                    (models.Q(user__isnull=False) & models.Q(guest_actor_hash=''))
                    | (models.Q(user__isnull=True) & ~models.Q(guest_actor_hash=''))
                ),
                name='ugc_reaction_exactly_one_actor',
            ),
            models.UniqueConstraint(
                fields=['submission', 'user'],
                condition=models.Q(user__isnull=False),
                name='uniq_ugc_reaction_user',
            ),
            models.UniqueConstraint(
                fields=['submission', 'guest_actor_hash'],
                condition=~models.Q(guest_actor_hash=''),
                name='uniq_ugc_reaction_guest',
            ),
        ]

    def __str__(self):
        actor = self.user_id or self.guest_actor_hash[:12]
        return f'{self.submission_id}:{actor}:{self.reaction_type}'


class UGCBookmark(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ugc_bookmarks',
        db_index=True,
    )
    submission = models.ForeignKey(
        UserNewsSubmission,
        on_delete=models.CASCADE,
        related_name='bookmarked_by',
        db_index=True,
    )

    class Meta:
        db_table = 'ugc_bookmarks'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'submission'], name='uniq_ugc_bookmark_user_submission'),
        ]
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['user', 'submission']),
        ]

    def __str__(self):
        return f'{self.user_id}: {self.submission_id}'


class UGCAnalytics(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    snapshot_date = models.DateField(unique=True, db_index=True)
    submission_views = models.PositiveIntegerField(default=0)
    submission_clicks = models.PositiveIntegerField(default=0)
    approval_rate = models.FloatField(default=0)
    rejection_rate = models.FloatField(default=0)
    report_count = models.PositiveIntegerField(default=0)
    trust_distribution = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ugc_analytics'
        ordering = ['-snapshot_date']

    def __str__(self):
        return f'UGC analytics {self.snapshot_date}'


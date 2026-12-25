"""
Core content models: Article, Blog, LiveNews, EPaper.

Key design decisions:

1. search_vector (tsvector): Generated/maintained by a PostgreSQL trigger
   (added in migration). Storing it as a column is faster than computing
   at query time. The GIN index on this column powers sub-100ms full-text
   search on 1M+ articles.

2. metadata JSONB: Flexible key-value store for article extras that don't
   warrant a dedicated column (e.g., reading_time, word_count, source_logo_url).
   GIN indexed for fast key existence queries.

3. view_count NOT stored in PostgreSQL directly on each request.
   Redis increments a counter (INCR article:{id}:views) and a Celery task
   syncs to DB every 10 minutes. This prevents 100k write-amplification
   on viral articles.

4. Soft delete on Article: Published content must survive for SEO
   (returning 410 is better than 404 for removed articles) and
   legal/audit purposes.

5. scheduled_at with Celery Beat: Admin sets a future datetime.
   Celery Beat scans every minute and publishes due articles.
   No cron jobs needed — fully DB-managed.
"""
import uuid
from django.db import models, transaction
from django.utils.text import slugify
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from apps.core.mixins import TimeStampMixin, SoftDeleteMixin, SoftDeleteManager
from apps.categories.models import Category

import logging
logger = logging.getLogger(__name__)


class Article(TimeStampMixin, SoftDeleteMixin):
    """
    Primary content unit. Covers both internally-written articles
    and articles imported from external News APIs.
    """

    class StatusChoice(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        IN_REVIEW = 'in_review', 'In Review'
        APPROVED = 'approved', 'Approved'
        SCHEDULED = 'scheduled', 'Scheduled'
        PUBLISHED = 'published', 'Published'
        REJECTED = 'rejected', 'Rejected'
        ARCHIVED = 'archived', 'Archived'

    class MediaType(models.TextChoices):
        IMAGE = 'image', 'Image'
        VIDEO = 'video', 'Video'

    class CoverageLevel(models.TextChoices):
        LOCAL = 'local', 'Local'
        DISTRICT = 'district', 'District'
        STATE = 'state', 'State'
        GLOBAL = 'global', 'Global'

    # ── Identity ──────────────────────────────────────────────────────────────
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.TextField(db_index=True)
    slug = models.SlugField(
        max_length=520,
        unique=True,
        db_index=True,
        help_text='Auto-generated from title. Used in URLs and sharing.'
    )
    summary = models.TextField(
        blank=True,
        help_text='Short preview shown in feed cards. 1-2 sentences.'
    )
    content = models.TextField(help_text='Full article body. Supports HTML.')
    thumbnail_url = models.TextField(blank=True)
    thumbnail_source = models.CharField(max_length=50, blank=True, help_text='Source of thumbnail (media_content, og_image, json_ld, fallback, etc.)')
    media_type = models.CharField(
        max_length=10,
        choices=MediaType.choices,
        default=MediaType.IMAGE,
        db_index=True,
        help_text='Controls frontend card rendering. Image articles use thumbnail_url; video articles use video_url plus thumbnail_url as poster.',
    )
    video_file = models.FileField(upload_to='articles/videos/%Y/%m/', blank=True)
    video_url = models.TextField(blank=True)
    video_duration_seconds = models.PositiveSmallIntegerField(default=0)

    # ── Classification ────────────────────────────────────────────────────────
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,       # Prevent accidental category deletion with articles
        related_name='articles',
        db_index=True,
    )
    author = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='authored_articles',
        help_text='NULL for API-imported articles.'
    )
    language = models.CharField(
        max_length=10,
        default='en',
        db_index=True,
        help_text='ISO 639-1 language code.'
    )

    # ── External Source (for News API imports) ────────────────────────────────
    source_url = models.TextField(
        blank=True,
        db_index=True,
        help_text='Original article URL. Unique constraint prevents re-import.'
    )
    source_name = models.CharField(
        max_length=200,
        blank=True,
        help_text='e.g., BBC News, Reuters, The Hindu'
    )
    provider = models.CharField(
        max_length=100,
        blank=True,
        help_text='Compact provider key for upstream source, e.g., tv9telugu, sakshi'
    )
    source_logo_url = models.URLField(max_length=500, blank=True)
    url_hash = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        unique=True,
        null=True,
        help_text='MD5 of source_url. Deduplication key for news API imports.'
    )

    # ── Status & Scheduling ───────────────────────────────────────────────────
    status = models.CharField(
        max_length=20,
        choices=StatusChoice.choices,
        default=StatusChoice.DRAFT,
        db_index=True,
    )
    is_featured = models.BooleanField(
        default=False,
        db_index=True,
        help_text='Featured articles appear in the top carousel.'
    )
    is_top_story = models.BooleanField(default=False, db_index=True)
    top_story_priority = models.PositiveSmallIntegerField(default=0)
    top_story_expires_at = models.DateTimeField(null=True, blank=True)
    is_breaking = models.BooleanField(default=False, db_index=True)
    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text='If set, Celery Beat publishes this article at this datetime.'
    )
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # ── SEO ───────────────────────────────────────────────────────────────────
    seo_title = models.CharField(max_length=200, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)
    seo_tags = models.JSONField(
        default=list,
        blank=True,
        help_text='["cricket", "ipl", "sports"]'
    )

    # ── Metrics (Redis-backed, synced by Celery) ──────────────────────────────
    view_count = models.PositiveIntegerField(
        default=0,
        help_text='Synced from Redis every 10 minutes. Not real-time.'
    )
    like_count = models.PositiveIntegerField(default=0, db_index=True)
    dislike_count = models.PositiveIntegerField(default=0, db_index=True)
    comment_count = models.PositiveIntegerField(
        default=0,
        db_index=True,
        help_text='Number of publicly visible published comments and replies.',
    )
    read_time_minutes = models.PositiveSmallIntegerField(
        default=0,
        help_text='Estimated reading time. Calculated on save.'
    )

    # ── Flexible Metadata ─────────────────────────────────────────────────────
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text='Flexible extra fields: word_count, image_credits, etc.'
    )

    # ── Regional / Location-aware fields (production-grade)
    state = models.CharField(max_length=50, blank=True, null=True, db_index=True)
    district = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    canonical_state = models.ForeignKey(
        'locations.State',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        help_text='Canonical state reference. Legacy state text remains the API/feed contract.',
    )
    canonical_district = models.ForeignKey(
        'locations.District',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        help_text='Canonical district reference. Derived legacy fields remain synchronized on write.',
    )
    canonical_subdistrict = models.ForeignKey(
        'locations.Subdistrict',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        help_text='Canonical subdistrict/mandal reference.',
    )
    canonical_village = models.ForeignKey(
        'locations.Village',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        help_text='Most specific canonical village/locality reference when available.',
    )

    is_regional = models.BooleanField(default=False, db_index=True)
    is_andhra = models.BooleanField(default=False, db_index=True)
    is_telangana = models.BooleanField(default=False, db_index=True)

    priority_score = models.FloatField(default=0.0, db_index=True)
    location_tags = models.JSONField(default=list, blank=True, help_text='List of matched location tags: ["Hyderabad","Telangana"]')
    coverage_level = models.CharField(
        max_length=20,
        choices=CoverageLevel.choices,
        default=CoverageLevel.GLOBAL,
        db_index=True,
        help_text='Audience reach for location-aware article visibility: local, district, state, or global.',
    )

    # ── Full-Text Search ──────────────────────────────────────────────────────
    search_vector = SearchVectorField(
        null=True,
        blank=True,
        help_text='PostgreSQL tsvector. Maintained by DB trigger in migration.'
    )

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        db_table = 'articles'
        verbose_name = 'Article'
        verbose_name_plural = 'Articles'
        ordering = ['-published_at', '-priority_score', '-created_at']
        indexes = [
            # GIN index on search_vector — core of full-text search
            GinIndex(fields=['search_vector'], name='article_search_vector_gin_idx'),
            # GIN on seo_tags JSONB for tag-based filtering
            GinIndex(fields=['seo_tags'], name='article_seo_tags_gin_idx'),
            # GIN on metadata JSONB for flexible queries
            GinIndex(fields=['metadata'], name='article_metadata_gin_idx'),
            # Composite: feed query — most common access pattern
            models.Index(
                fields=['status', 'language', 'published_at'],
                name='article_feed_idx',
            ),
            # Composite: category feed
            models.Index(
                fields=['category', 'status', 'published_at'],
                name='article_category_feed_idx',
            ),
            # For featured carousel
            models.Index(fields=['is_featured', 'status', 'published_at']),
            # For scheduled publisher task
            models.Index(fields=['status', 'scheduled_at']),
            models.Index(fields=['coverage_level', 'status', 'published_at'], name='article_coverage_feed_idx'),
        ]
        constraints = [
            # Prevent reimporting the same external URL
            models.UniqueConstraint(
                fields=['url_hash'],
                condition=models.Q(url_hash__isnull=False),
                name='unique_article_url_hash',
            )
        ]

    def __str__(self):
        return f'{self.title[:80]} [{self.status}]'

    @classmethod
    def generate_unique_slug(cls, title: str, exclude_pk=None) -> str:
        base_slug = slugify(title or '')[:480] or f'article-{uuid.uuid4().hex[:12]}'
        slug = base_slug
        counter = 1
        qs = cls.all_objects.all()
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)
        while qs.filter(slug=slug).exists():
            suffix = f'-{counter}'
            slug = f'{base_slug[:520 - len(suffix)]}{suffix}'
            counter += 1
        return slug

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self.generate_unique_slug(self.title, exclude_pk=self.pk)

        # Defensive: ensure `location_tags` is never None before persisting.
        # Some ingestion paths may set this to None; DB enforces NOT NULL on JSONField.
        if getattr(self, 'location_tags', None) is None:
            try:
                self.location_tags = []
            except Exception:
                self.location_tags = []

        # Auto-calculate reading time on content change
        if self.content:
            word_count = len(self.content.split())
            self.read_time_minutes = max(1, round(word_count / 200))  # 200 wpm average
            self.metadata['word_count'] = word_count

        if self.video_file:
            self.media_type = self.MediaType.VIDEO

        super().save(*args, **kwargs)

        resolved_video_url = ''
        try:
            if self.video_file:
                resolved_video_url = self.video_file.url
        except Exception:
            resolved_video_url = ''

        if resolved_video_url and self.video_url != resolved_video_url:
            self.video_url = resolved_video_url
            super().save(update_fields=['video_url', 'updated_at'])

    @property
    def is_published(self):
        return self.status == self.StatusChoice.PUBLISHED

    @property
    def absolute_url(self):
        return f'/articles/{self.slug}/'


class ArticleMedia(TimeStampMixin):
    """Ordered media gallery for an article.

    The legacy Article thumbnail/video fields remain the primary card contract.
    This table adds optional swipeable image/video slides for richer article
    detail screens without breaking older APK builds.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(
        Article,
        on_delete=models.CASCADE,
        related_name='media_items',
        db_index=True,
    )
    media_type = models.CharField(max_length=10, choices=Article.MediaType.choices, db_index=True)
    file = models.FileField(upload_to='articles/media/%Y/%m/', blank=True)
    url = models.TextField(blank=True)
    thumbnail_url = models.TextField(blank=True)
    caption = models.CharField(max_length=255, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0, db_index=True)
    is_primary = models.BooleanField(default=False, db_index=True)

    class Meta:
        db_table = 'article_media'
        ordering = ['sort_order', 'created_at', 'id']
        indexes = [
            models.Index(fields=['article', 'sort_order'], name='article_med_article_90d710_idx'),
            models.Index(fields=['article', 'is_primary'], name='article_med_article_541828_idx'),
            models.Index(fields=['media_type'], name='article_med_media_t_fbfd07_idx'),
        ]

    @property
    def resolved_url(self) -> str:
        if self.file:
            try:
                return self.file.url
            except Exception:
                pass
        return self.url or ''

    def clean(self):
        super().clean()
        if not self.file and not (self.url or '').strip():
            from django.core.exceptions import ValidationError

            raise ValidationError({'url': 'Provide either an uploaded file or a media URL.'})

    @transaction.atomic
    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        resolved_url = self.resolved_url
        if resolved_url and self.url != resolved_url:
            self.url = resolved_url
            super().save(update_fields=['url', 'updated_at'])

    def __str__(self):
        return f'{self.article_id}: {self.media_type} #{self.sort_order}'


class ArticleReaction(TimeStampMixin):
    class ReactionType(models.TextChoices):
        LIKE = 'like', 'Like'
        DISLIKE = 'dislike', 'Dislike'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(
        Article,
        on_delete=models.CASCADE,
        related_name='reactions',
        db_index=True,
    )
    user = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='article_reactions',
        null=True,
        blank=True,
        db_index=True,
    )
    guest_actor_hash = models.CharField(max_length=64, blank=True, db_index=True)
    reaction_type = models.CharField(max_length=10, choices=ReactionType.choices, db_index=True)

    class Meta:
        db_table = 'article_reactions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['article', 'reaction_type']),
            models.Index(fields=['article', 'created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                check=(
                    (models.Q(user__isnull=False) & models.Q(guest_actor_hash=''))
                    | (models.Q(user__isnull=True) & ~models.Q(guest_actor_hash=''))
                ),
                name='article_reaction_exactly_one_actor',
            ),
            models.UniqueConstraint(
                fields=['article', 'user'],
                condition=models.Q(user__isnull=False),
                name='uniq_article_reaction_user',
            ),
            models.UniqueConstraint(
                fields=['article', 'guest_actor_hash'],
                condition=~models.Q(guest_actor_hash=''),
                name='uniq_article_reaction_guest',
            ),
        ]

    def __str__(self):
        actor = self.user_id or self.guest_actor_hash[:12]
        return f'{self.article_id}:{actor}:{self.reaction_type}'


class ArticleComment(TimeStampMixin):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PUBLISHED = 'published', 'Published'
        HELD = 'held', 'Held'
        REJECTED = 'rejected', 'Rejected'
        HIDDEN = 'hidden', 'Hidden'
        DELETED = 'deleted', 'Deleted'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(
        Article,
        on_delete=models.CASCADE,
        related_name='comments',
        db_index=True,
    )
    author = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='article_comments',
        db_index=True,
    )
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        related_name='replies',
        null=True,
        blank=True,
        db_index=True,
    )
    content = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    moderation_reason = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_article_comments',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    deleted_by = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='deleted_article_comments',
    )
    delete_reason = models.TextField(blank=True)

    class Meta:
        db_table = 'article_comments'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['article', 'status', 'created_at']),
            models.Index(fields=['parent', 'status', 'created_at']),
            models.Index(fields=['author', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                check=~models.Q(parent=models.F('id')),
                name='article_comment_parent_not_self',
            ),
        ]

    @property
    def is_public(self) -> bool:
        return self.status == self.Status.PUBLISHED and self.deleted_at is None

    def __str__(self):
        return f'{self.article_id}:{self.author_id}:{self.status}'


class ArticleCommentModerationLog(models.Model):
    class Source(models.TextChoices):
        USER = 'user', 'User'
        MODERATOR = 'moderator', 'Moderator'
        AUTHOR_EDIT = 'author_edit', 'Author Edit'
        SYSTEM = 'system', 'System'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    comment = models.ForeignKey(
        ArticleComment,
        on_delete=models.CASCADE,
        related_name='moderation_logs',
    )
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    actor = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='article_comment_moderation_logs',
    )
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.SYSTEM, db_index=True)
    reason = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'article_comment_moderation_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['comment', 'created_at']),
            models.Index(fields=['source', 'created_at']),
            models.Index(fields=['from_status', 'to_status']),
        ]

    def __str__(self):
        return f'{self.comment_id}: {self.from_status} -> {self.to_status}'


class ArticleCommentReport(TimeStampMixin):
    class Reason(models.TextChoices):
        SPAM = 'spam', 'Spam'
        ABUSE = 'abuse', 'Abuse'
        HATE = 'hate', 'Hate'
        HARASSMENT = 'harassment', 'Harassment'
        MISINFORMATION = 'misinformation', 'Misinformation'
        SEXUAL_CONTENT = 'sexual_content', 'Sexual Content'
        VIOLENCE = 'violence', 'Violence'
        PERSONAL_INFORMATION = 'personal_information', 'Personal Information'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        REVIEWED = 'reviewed', 'Reviewed'
        DISMISSED = 'dismissed', 'Dismissed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    comment = models.ForeignKey(
        ArticleComment,
        on_delete=models.CASCADE,
        related_name='reports',
    )
    reporter = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='article_comment_reports',
    )
    reason = models.CharField(max_length=40, choices=Reason.choices)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_article_comment_reports',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'article_comment_reports'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['comment', 'status', 'created_at']),
            models.Index(fields=['reporter', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['comment', 'reporter'], name='uniq_article_comment_reporter'),
        ]

    def __str__(self):
        return f'{self.reason}: {self.comment_id}'


class ArticleReport(TimeStampMixin):
    class Reason(models.TextChoices):
        MISINFORMATION = 'misinformation', 'Misinformation'
        INAPPROPRIATE = 'inappropriate', 'Inappropriate'
        SPAM = 'spam', 'Spam'
        COPYRIGHT = 'copyright', 'Copyright'
        OTHER = 'other', 'Other'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        REVIEWED = 'reviewed', 'Reviewed'
        DISMISSED = 'dismissed', 'Dismissed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(
        Article,
        on_delete=models.CASCADE,
        related_name='story_reports',
    )
    reporter = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='article_story_reports',
        null=True,
        blank=True,
    )
    guest_actor_hash = models.CharField(max_length=64, blank=True, db_index=True)
    reason = models.CharField(max_length=40, choices=Reason.choices)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_article_story_reports',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'article_story_reports'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['article', 'status', 'created_at']),
            models.Index(fields=['reporter', 'created_at']),
            models.Index(fields=['status', 'created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                check=(
                    (models.Q(reporter__isnull=False) & models.Q(guest_actor_hash=''))
                    | (models.Q(reporter__isnull=True) & ~models.Q(guest_actor_hash=''))
                ),
                name='article_report_exactly_one_actor',
            ),
            models.UniqueConstraint(
                fields=['article', 'reporter'],
                condition=models.Q(reporter__isnull=False),
                name='uniq_article_story_reporter',
            ),
            models.UniqueConstraint(
                fields=['article', 'guest_actor_hash'],
                condition=~models.Q(guest_actor_hash=''),
                name='uniq_article_story_report_guest',
            ),
        ]

    def __str__(self):
        actor = self.reporter_id or self.guest_actor_hash[:12]
        return f'{self.reason}: {self.article_id}:{actor}'


class ArticleWorkflowLog(models.Model):
    class Action(models.TextChoices):
        SUBMIT_FOR_REVIEW = 'submit_for_review', 'Submit for Review'
        APPROVE = 'approve', 'Approve'
        REJECT = 'reject', 'Reject'
        PUBLISH = 'publish', 'Publish'
        ARCHIVE = 'archive', 'Archive'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    article = models.ForeignKey(
        Article,
        on_delete=models.CASCADE,
        related_name='workflow_logs',
    )
    actor = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='article_workflow_logs',
    )
    action = models.CharField(max_length=30, choices=Action.choices)
    old_status = models.CharField(max_length=20)
    new_status = models.CharField(max_length=20)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'article_workflow_logs'
        indexes = [
            models.Index(fields=['article', 'created_at']),
            models.Index(fields=['action']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.action}: {self.article_id}'


class Blog(TimeStampMixin, SoftDeleteMixin):
    """
    Short-form content (max 60 words) written by admin or contributors.
    Separate from Article for clean separation of content types.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=300)
    slug = models.SlugField(max_length=320, unique=True, db_index=True)
    content = models.TextField(help_text='Max 60 words — enforced in serializer.')
    thumbnail_url = models.URLField(max_length=500, blank=True)

    author = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        related_name='blogs',
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='blogs',
        null=True,
        blank=True,
    )

    # ── SEO ───────────────────────────────────────────────────────────────────
    seo_title = models.CharField(max_length=200, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)
    seo_tags = models.JSONField(default=list, blank=True)

    # ── Status ────────────────────────────────────────────────────────────────
    is_published = models.BooleanField(default=False, db_index=True)
    scheduled_at = models.DateTimeField(null=True, blank=True, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)

    view_count = models.PositiveIntegerField(default=0)

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        db_table = 'blogs'
        ordering = ['-published_at', '-created_at']
        indexes = [
            models.Index(fields=['is_published', 'published_at']),
            models.Index(fields=['author', 'is_published']),
        ]

    def __str__(self):
        return self.title


class LiveNews(TimeStampMixin):
    """
    Admin-embedded YouTube live streams.
    Lightweight model — just URL + metadata.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=300)
    youtube_url = models.URLField(max_length=500)
    youtube_video_id = models.CharField(
        max_length=50,
        blank=True,
        help_text='Extracted from URL for embed. e.g., dQw4w9WgXcQ',
        unique=True
    )
    thumbnail_url = models.URLField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    channel_name = models.CharField(max_length=200, blank=True)
    language = models.CharField(max_length=10, default='te', db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    autoplay = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = 'live_news'
        ordering = ['sort_order', '-created_at']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if self.youtube_url and not self.youtube_video_id:
            self.youtube_video_id = self.extract_youtube_video_id(self.youtube_url)
        super().save(*args, **kwargs)

    @staticmethod
    def extract_youtube_video_id(url: str) -> str:
        import re

        patterns = [
            r'(?:v=|/v/|youtu\.be/|/embed/|/live/)([a-zA-Z0-9_-]{11})',
        ]
        for pattern in patterns:
            match = re.search(pattern, str(url or ''))
            if match:
                return match.group(1)
        return ''


class NewsVideo(TimeStampMixin):
    """Normalized YouTube videos for the Telugu video-news feed.

    This model stores both live streams and uploaded videos. Ingestion tasks
    populate `is_live`, `is_trending`, `video_priority`, and other metadata.
    """
    class CoverageLevel(models.TextChoices):
        LOCAL = 'local', 'Local'
        DISTRICT = 'district', 'District'
        STATE = 'state', 'State'
        GLOBAL = 'global', 'Global'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=400)
    youtube_video_id = models.CharField(max_length=50, unique=True, help_text='YouTube video id (11 chars)')
    youtube_url = models.URLField(max_length=1000, blank=True)
    thumbnail_url = models.URLField(max_length=500, blank=True)
    video_file = models.FileField(upload_to='news_videos/%Y/%m/', blank=True, help_text='Uploaded video file for admin-created videos/shorts.')
    video_url = models.URLField(max_length=1000, blank=True, help_text='Public URL for uploaded video creative or external video.')
    thumbnail_file = models.ImageField(upload_to='news_videos/thumbnails/%Y/%m/', blank=True, help_text='Uploaded thumbnail for admin-created videos/shorts.')
    description = models.TextField(blank=True)
    channel_name = models.CharField(max_length=200, blank=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # Flags
    is_live = models.BooleanField(default=False, db_index=True)
    is_trending = models.BooleanField(default=False, db_index=True)
    is_breaking = models.BooleanField(default=False, db_index=True)
    is_short = models.BooleanField(default=False, db_index=True)

    # Priority used to sort in the combined feed (higher first)
    video_priority = models.IntegerField(default=0, db_index=True)

    # Regional metadata
    state = models.CharField(max_length=50, blank=True, null=True, db_index=True)
    district = models.CharField(max_length=150, blank=True, db_index=True)
    city = models.CharField(max_length=150, blank=True, db_index=True)
    subdistrict = models.CharField(max_length=150, blank=True, db_index=True)
    village = models.CharField(max_length=150, blank=True, db_index=True)
    location_tags = models.JSONField(default=list, blank=True)
    coverage_level = models.CharField(
        max_length=20,
        choices=CoverageLevel.choices,
        default=CoverageLevel.GLOBAL,
        db_index=True,
        help_text='Audience reach for location-aware video visibility: local, district, state, or global.',
    )
    language = models.CharField(max_length=10, default='te', db_index=True)

    # Optional metrics
    views_count = models.BigIntegerField(default=0)
    likes_count = models.BigIntegerField(default=0)
    concurrent_viewers = models.BigIntegerField(default=0)
    duration_seconds = models.IntegerField(default=0)

    class Meta:
        db_table = 'news_videos'
        ordering = ['-video_priority', '-published_at']
        indexes = [
            models.Index(fields=['video_priority'], name='newsvideo_priority_idx'),
            models.Index(fields=['published_at'], name='newsvideo_published_idx'),
            models.Index(fields=['is_live'], name='newsvideo_is_live_idx'),
            models.Index(fields=['is_trending'], name='newsvideo_is_trending_idx'),
            models.Index(fields=['is_breaking'], name='newsvideo_is_breaking_idx'),
            models.Index(fields=['is_short'], name='newsvideo_is_short_idx'),
            models.Index(fields=['state', 'district'], name='newsvideo_state_district_idx'),
            models.Index(fields=['coverage_level', 'published_at'], name='newsvideo_coverage_idx'),
        ]

    def __str__(self):
        return f'{self.title[:120]} ({self.channel_name})'

    def save(self, *args, **kwargs):
        """Save locally by default; optional callers may request YouTube enrichment.

        Behavior:
        - Normal admin/test/manual saves never call external APIs.
        - If `youtube_url` contains a direct video ID, fill `youtube_video_id` locally
          when it is missing.
        - Ingestion callers that truly need legacy enrichment can pass
          `enrich_from_youtube=True`.
        """
        enrich_from_youtube = bool(kwargs.pop('enrich_from_youtube', False))
        if self.youtube_url:
            # Prefer explicit video id in URL
            vid = self._extract_video_id(self.youtube_url)
            channel = ''
            if not vid:
                channel = self._extract_channel_id(self.youtube_url)
            if vid and not self.youtube_video_id:
                self.youtube_video_id = vid

            if enrich_from_youtube and (vid or channel):
                try:
                    self._populate_from_youtube_api(video_id=vid or None, channel_id=channel or None)
                except Exception:
                    # Don't fail saving the model if external API is unavailable
                    logger.exception('NewsVideo: YouTube API fetch failed')

        if not self.youtube_video_id:
            self.youtube_video_id = f'local-{uuid.uuid4().hex[:32]}'

        super().save(*args, **kwargs)

        resolved_video_url = ''
        resolved_thumbnail_url = ''
        try:
            if self.video_file:
                resolved_video_url = self.video_file.url
        except Exception:
            resolved_video_url = ''
        try:
            if self.thumbnail_file:
                resolved_thumbnail_url = self.thumbnail_file.url
        except Exception:
            resolved_thumbnail_url = ''

        update_fields = []
        if resolved_video_url:
            if self.video_url != resolved_video_url:
                self.video_url = resolved_video_url
                update_fields.append('video_url')
            if not self.youtube_url or self.youtube_url.startswith('https://local.varadhi.invalid/'):
                self.youtube_url = resolved_video_url
                update_fields.append('youtube_url')
        if resolved_thumbnail_url and self.thumbnail_url != resolved_thumbnail_url:
            self.thumbnail_url = resolved_thumbnail_url
            update_fields.append('thumbnail_url')
        if update_fields:
            update_fields.append('updated_at')
            super().save(update_fields=list(dict.fromkeys(update_fields)))

    @staticmethod
    def _extract_video_id(url: str) -> str:
        import re
        patterns = [
            r'(?:v=|/v/|youtu\.be/|/embed/)([a-zA-Z0-9_-]{11})',
        ]
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        return ''

    @staticmethod
    def _extract_channel_id(url: str) -> str:
        import re
        # Matches '/channel/<id>', '/user/<name>' and '/c/<custom>' patterns
        patterns = [r'channel/([A-Za-z0-9_-]+)', r'user/([A-Za-z0-9_-]+)', r'c/([A-Za-z0-9_-]+)']
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        return ''

    def _populate_from_youtube_api(self, video_id: str = None, channel_id: str = None):
        """Populate model fields from YouTube Data API v3.

        Requires `YOUTUBE_API_KEY` in environment or `settings.YOUTUBE_API_KEY`.
        """
        import os
        from requests import RequestException
        try:
            from .services import fetch_youtube_video_snippet, search_latest_video_for_channel
        except Exception:
            logger.exception('YouTube service helpers not available; skipping fetch')
            return

        api_key = os.environ.get('YOUTUBE_API_KEY')
        if not api_key:
            try:
                from django.conf import settings
                api_key = getattr(settings, 'YOUTUBE_API_KEY', None)
            except Exception:
                api_key = None

        if not api_key:
            logger.debug('YOUTUBE_API_KEY not set; skipping YouTube API fetch for LiveNews.')
            return

        snippet = None
        item = None
        # If channel_id provided, fetch latest video id via search endpoint
        if channel_id and not video_id:
            try:
                search_item = search_latest_video_for_channel(channel_id, api_key)
                if search_item:
                    # search_item.id may be dict with videoId
                    vid = None
                    sid = search_item.get('id') or {}
                    if isinstance(sid, dict):
                        vid = sid.get('videoId')
                    else:
                        vid = sid
                    video_id = vid or video_id
                    snippet = search_item.get('snippet')
            except RequestException as exc:
                logger.exception('YouTube search API failed for channel %s: %s', channel_id, exc)
                return
            except Exception:
                logger.exception('Unexpected error during YouTube channel search for %s', channel_id)
                return

        # If we have a video_id, fetch video details
        if video_id and not snippet:
            try:
                item = fetch_youtube_video_snippet(video_id, api_key)
                if item:
                    snippet = item.get('snippet') or {}
            except RequestException as exc:
                logger.exception('YouTube videos API failed for video %s: %s', video_id, exc)
                return
            except Exception:
                logger.exception('Unexpected error fetching YouTube video %s', video_id)
                return

        if snippet:
            # Ensure we store a valid 11-char video id
            if video_id:
                self.youtube_video_id = video_id

            # Update metadata fields if available
            try:
                self.title = self.title or (snippet.get('title') or '')[:300]
                thumbnails = snippet.get('thumbnails', {})
                thumb = thumbnails.get('high') or thumbnails.get('medium') or thumbnails.get('default')
                if thumb:
                    self.thumbnail_url = thumb.get('url', '')
                self.description = snippet.get('description', '')
                self.channel_name = snippet.get('channelTitle', '')
            except Exception:
                logger.exception('Failed populating LiveNews fields for video %s', video_id)
                return


class EPaper(TimeStampMixin, SoftDeleteMixin):
    """
    Digital newspaper editions uploaded as PDFs.
    PDF stored in S3; users access via pre-signed URL.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=300)
    pdf_file = models.FileField(
        upload_to='epapers/%Y/%m/',
        help_text='Uploaded to S3 via django-storages. Returns S3 URL.'
    )
    thumbnail_url = models.URLField(max_length=500, blank=True)
    edition_date = models.DateField(db_index=True)
    publisher_name = models.CharField(max_length=200, blank=True)
    language = models.CharField(max_length=10, default='en')
    page_count = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        db_table = 'epapers'
        ordering = ['-edition_date']

    def __str__(self):
        return f'{self.title} — {self.edition_date}'


class TTSCache(models.Model):
    """Cache for generated text-to-speech audio files.

    Stores a content hash and the generated MP3 file path so audio can
    be reused instead of regenerating on every request.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    content_hash = models.CharField(max_length=64, unique=True, db_index=True)
    content_type = models.CharField(max_length=20, blank=True, help_text='article|blog')
    object_id = models.UUIDField(null=True, blank=True)
    file = models.FileField(upload_to='tts/%Y/%m/', max_length=500, blank=True)
    status = models.CharField(max_length=20, default='pending', db_index=True, help_text='pending|success|failed')
    failure_reason = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'tts_cache'
        ordering = ['-created_at']

    def __str__(self):
        return f'TTS {self.content_hash[:8]} ({self.file.name if self.file else "no-file"})'


class TTSMetrics(models.Model):
    """Daily aggregated metrics for TTS subsystem.

    Stored counts are simple integers aggregated once per day by a Celery task.
    """
    date = models.DateField(db_index=True)
    generated = models.PositiveIntegerField(default=0)
    cache_hits = models.PositiveIntegerField(default=0)
    cache_misses = models.PositiveIntegerField(default=0)
    failures = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'tts_metrics'
        unique_together = [('date',)]

    def __str__(self):
        return f'TTSMetrics {self.date} gen={self.generated} hits={self.cache_hits} fails={self.failures}'


class ReadingHistory(models.Model):
    """Tracks user reading history for recommendation and personalization.

    Stores a record each time a user views an article (authenticated users only).
    Kept intentionally lightweight for fast inserts and efficient pruning.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey('accounts.User', on_delete=models.CASCADE, related_name='reading_history', db_index=True)
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='read_events', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'reading_history'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['article', 'created_at']),
        ]

    def __str__(self):
        return f'{self.user.email} read {self.article.slug} @ {self.created_at.isoformat()}'


class RecommendationStats(models.Model):
    """Daily aggregated recommendation metrics per article.

    Aggregated periodically from Redis counters by a Celery task.
    """
    date = models.DateField(db_index=True)
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='recommendation_stats')
    impressions = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    dwell_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'recommendation_stats'
        unique_together = [('date', 'article')]

    def __str__(self):
        return f'RecStats {self.date} article={self.article_id} imp={self.impressions} clk={self.clicks}'


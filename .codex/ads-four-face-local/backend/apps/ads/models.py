"""
Ad management system.

Ads are served between feed items based on display_frequency.
display_frequency = 5 means: show an ad after every 5 articles.

New events and aggregate counters commit together in the database.
Legacy Redis balances are imported incrementally without deleting live keys.
"""
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from apps.core.mixins import TimeStampMixin, SoftDeleteMixin, SoftDeleteManager


class AdBanner(TimeStampMixin, SoftDeleteMixin):

    class PlacementZone(models.TextChoices):
        FEED = 'feed', 'News Feed (between articles)'
        ARTICLE = 'article', 'Inside Article'
        SPLASH = 'splash', 'App Open Splash'
        SEARCH = 'search', 'Search Results'
        HOME_TOP = 'home_top', 'Home Top'
        CATEGORY = 'category', 'Category Feed'
        UGC_FEED = 'ugc_feed', 'UGC Feed'
        VIDEO_FEED = 'video_feed', 'Video Feed'
        ARTICLE_END = 'article_end', 'Article End'

    class AdType(models.TextChoices):
        BANNER = 'banner', 'Banner Image'
        BOX = 'box', 'Box-Type Ad'
        THREE_D = 'three_d', '3D Ad'
        INTERSTITIAL = 'interstitial', 'Full Screen Interstitial'
        NATIVE = 'native', 'Native Feed Ad'
        VIDEO = 'video', 'Video Ad'
        POSTER = 'poster', 'Poster Ad'
        SPONSORED_CARD = 'sponsored_card', 'Sponsored Card'
        BREAKING_STRIP = 'breaking_strip', 'Breaking Strip'
        LOCAL_LISTING = 'local_listing', 'Local Listing'
        FULL_SCREEN = 'full_screen', 'Full Screen'
        BOTTOM_STICKY = 'bottom_sticky', 'Bottom Sticky'

    class TargetScope(models.TextChoices):
        GLOBAL = 'global', 'Global'
        AREA = 'area', 'Area'

    class PresentationMode(models.TextChoices):
        SINGLE_IMAGE = 'single_image', 'Existing presentation'
        FOUR_FACES = 'four_faces', 'Four-face 3D'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(
        max_length=200,
        help_text='Internal label for admin. Not shown to users.'
    )
    image = models.ImageField(
        upload_to='ads/images/%Y/%m/',
        blank=True,
        help_text='Uploaded ad image or video poster/thumbnail.'
    )
    presentation_mode = models.CharField(max_length=20, choices=PresentationMode.choices,
                                          default=PresentationMode.SINGLE_IMAGE)
    image_url = models.URLField(
        max_length=500,
        blank=True,
        help_text='S3/CDN URL of ad image or video thumbnail uploaded from admin panel.'
    )
    video_file = models.FileField(
        upload_to='ads/videos/%Y/%m/',
        blank=True,
        help_text='Uploaded video creative. Used when ad_type is video.'
    )
    video_url = models.URLField(
        max_length=1000,
        blank=True,
        help_text='S3/CDN URL of video creative. Required when ad_type is video unless video_file is uploaded.'
    )
    destination_url = models.URLField(
        max_length=1000,
        blank=True,
        help_text='Where user lands after clicking the ad.'
    )
    ad_type = models.CharField(
        max_length=20,
        choices=AdType.choices,
        default=AdType.BANNER,
        db_index=True,
    )
    placement_zone = models.CharField(
        max_length=20,
        choices=PlacementZone.choices,
        default=PlacementZone.FEED,
        db_index=True,
    )
    target_scope = models.CharField(
        max_length=20,
        choices=TargetScope.choices,
        default=TargetScope.GLOBAL,
        db_index=True,
    )
    campaign = models.ForeignKey('AdCampaign', null=True, blank=True, on_delete=models.PROTECT,
                                 related_name='creatives')
    area = models.ForeignKey(
        'AdvertisementArea',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='ad_banners',
    )

    # How often to show this ad: every N articles in the feed
    display_frequency = models.PositiveSmallIntegerField(
        default=5,
        help_text='Show this ad after every N articles. Lower = more frequent.'
    )
    display_duration_seconds = models.PositiveSmallIntegerField(
        default=0,
        help_text='How long the frontend should display timed ad formats. 0 lets the frontend use its default duration.',
    )
    daily_max_impressions_per_user = models.PositiveSmallIntegerField(
        default=0,
        help_text='Maximum impression/viewability events per user/device per local day. 0 uses the global default cap.',
    )

    is_active = models.BooleanField(default=True, db_index=True)

    # Campaign dates
    start_date = models.DateTimeField(null=True, blank=True, db_index=True)
    end_date = models.DateTimeField(null=True, blank=True, db_index=True)

    # Metrics — synced from Redis
    impression_count = models.PositiveIntegerField(default=0)
    click_count = models.PositiveIntegerField(default=0)
    viewable_impression_count = models.PositiveIntegerField(default=0, editable=False)
    verified_impression_count = models.PositiveIntegerField(default=0, editable=False)
    legacy_impression_count = models.PositiveIntegerField(default=0, editable=False)
    legacy_cache_impressions_imported = models.PositiveBigIntegerField(default=0, editable=False)
    legacy_cache_clicks_imported = models.PositiveBigIntegerField(default=0, editable=False)
    metrics_reset_at = models.DateTimeField(null=True, blank=True, editable=False)

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        db_table = 'ad_banners'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['placement_zone', 'is_active']),
            models.Index(fields=['placement_zone', 'target_scope', 'is_active']),
            models.Index(fields=['area', 'is_active']),
            models.Index(fields=['is_active', 'start_date', 'end_date']),
        ]
        constraints = [models.CheckConstraint(
            condition=models.Q(presentation_mode='single_image') | models.Q(presentation_mode='four_faces', ad_type='three_d'),
            name='ad_presentation_format_valid')]

    def __str__(self):
        return f'{self.title} [{self.ad_type}] — {self.placement_zone}'

    @property
    def resolved_image_url(self) -> str:
        if self.image:
            try:
                return self.image.url
            except Exception:
                pass
        return self.image_url or ''

    @property
    def resolved_video_url(self) -> str:
        if self.video_file:
            try:
                return self.video_file.url
            except Exception:
                pass
        return self.video_url or ''

    @property
    def ctr(self) -> float:
        """Click-through rate as a percentage."""
        if self.impression_count == 0:
            return 0.0
        return round((self.click_count / self.impression_count) * 100, 2)

    @property
    def is_running(self) -> bool:
        """Check if ad is within campaign dates."""
        from django.utils import timezone
        now = timezone.now()
        if self.start_date and now < self.start_date:
            return False
        if self.end_date and now > self.end_date:
            return False
        return self.is_active

    def clean(self):
        super().clean()
        if self.presentation_mode == self.PresentationMode.FOUR_FACES:
            if self.ad_type != self.AdType.THREE_D:
                raise ValidationError({'presentation_mode': 'Four-face presentation requires three_d format.'})
            if self.pk and self.variants.exists():
                raise ValidationError({'presentation_mode': 'Four-face creatives cannot have variants.'})
            if self.is_active and (not self.pk or self.faces.count() != 4):
                raise ValidationError({'is_active': 'Upload all four faces before enabling this creative.'})
        if self.target_scope == self.TargetScope.AREA and not self.area_id:
            raise ValidationError({'area': 'Area-targeted ads require an advertisement area.'})
        if self.target_scope == self.TargetScope.GLOBAL:
            self.area = None
        if self.ad_type == self.AdType.VIDEO and not (self.video_url or self.video_file):
            raise ValidationError({'video_url': 'video_url or video_file is required for video ads.'})
        if self.ad_type != self.AdType.VIDEO and not (self.image_url or self.image):
            raise ValidationError({'image_url': 'image_url or image upload is required for non-video ads.'})


class AdCreativeFace(TimeStampMixin):
    class Face(models.TextChoices):
        FRONT = 'front', 'Front'
        RIGHT = 'right', 'Right'
        BACK = 'back', 'Back'
        LEFT = 'left', 'Left'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ad = models.ForeignKey(AdBanner, on_delete=models.PROTECT, related_name='faces')
    face = models.CharField(max_length=5, choices=Face.choices)
    image = models.ImageField(upload_to='ads/faces/%Y/%m/', blank=True)
    image_url = models.URLField(max_length=1000, blank=True)

    class Meta:
        ordering = ['face']
        constraints = [
            models.UniqueConstraint(fields=['ad', 'face'], name='unique_ad_creative_face'),
            models.CheckConstraint(condition=models.Q(face__in=['front', 'right', 'back', 'left']), name='ad_face_name_valid'),
            models.CheckConstraint(condition=(~models.Q(image='') & models.Q(image_url='')) |
                                   (models.Q(image='') & ~models.Q(image_url='')), name='ad_face_one_source'),
        ]

    @property
    def resolved_image_url(self):
        return self.image.url if self.image else self.image_url


class AdExposure(models.Model):
    """Opaque, expiring offer bound to the actor, placement and creative revision."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ad = models.ForeignKey(AdBanner, on_delete=models.PROTECT, related_name='exposures')
    actor_hash = models.CharField(max_length=32)
    placement_zone = models.CharField(max_length=20)
    creative_revision = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    rendered_at = models.DateTimeField(null=True, blank=True)
    viewable_at = models.DateTimeField(null=True, blank=True)
    campaign = models.ForeignKey('AdCampaign', null=True, blank=True, on_delete=models.PROTECT,
                                 related_name='exposures')
    variant = models.ForeignKey('AdCreativeVariant', null=True, blank=True, on_delete=models.PROTECT,
                                related_name='exposures')
    language = models.CharField(max_length=10, blank=True)
    category = models.CharField(max_length=100, blank=True)
    location = models.JSONField(default=dict, blank=True)
    video_duration_ms = models.PositiveIntegerField(default=0)
    watch_time_ms = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=['campaign', 'rendered_at', 'expires_at'], name='ad_offer_reservations_idx')]


class AdDeliveryEvent(models.Model):
    """Durable event ledger; aggregates and deduplication commit together."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ad = models.ForeignKey(AdBanner, on_delete=models.PROTECT, related_name='delivery_events')
    exposure = models.ForeignKey(AdExposure, null=True, blank=True, on_delete=models.PROTECT)
    actor_hash = models.CharField(max_length=32)
    event_type = models.CharField(max_length=20)
    counts_impression = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    watch_time_ms = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['exposure', 'event_type'], name='ad_exposure_event_unique')]
        indexes = [models.Index(fields=['ad', 'actor_hash', 'created_at']),
                   models.Index(fields=['counts_impression', 'created_at'])]


class AdOpportunity(models.Model):
    """V2 decision slot requests only; inventory-list requests are not ad slots."""
    placement_zone = models.CharField(max_length=20)
    filled = models.BooleanField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    actor_hash = models.CharField(max_length=32, blank=True)
    language = models.CharField(max_length=10, blank=True)
    category = models.CharField(max_length=100, blank=True)
    location = models.JSONField(default=dict, blank=True)


class AdvertisementArea(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    state = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    village = models.CharField(max_length=150, blank=True)
    subdistrict = models.CharField(max_length=150, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'advertisement_areas'
        ordering = ['sort_order', 'name']
        indexes = [
            models.Index(fields=['is_active', 'sort_order']),
            models.Index(fields=['state', 'district', 'city']),
        ]

    def __str__(self):
        return self.name

    @property
    def coverage_level(self) -> str:
        for field in ('village', 'subdistrict', 'city', 'district', 'state'):
            if (getattr(self, field, '') or '').strip():
                return field
        return 'local'


class AdvertisementPricing(TimeStampMixin):
    class AdType(models.TextChoices):
        LOCAL = 'local', 'Local Advertisement'
        MAIN = 'main', 'Main Advertisement'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ad_type = models.CharField(max_length=10, choices=AdType.choices, db_index=True)
    area = models.ForeignKey(
        AdvertisementArea,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='pricing',
    )
    duration_days = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'advertisement_pricing'
        ordering = ['ad_type', 'area__name', 'duration_days']
        constraints = [
            models.UniqueConstraint(fields=['ad_type', 'area', 'duration_days'], name='uniq_ad_pricing_type_area_duration'),
        ]
        indexes = [
            models.Index(fields=['ad_type', 'area', 'duration_days', 'is_active']),
            models.Index(fields=['ad_type', 'duration_days', 'is_active']),
        ]

    def clean(self):
        super().clean()
        if self.ad_type == self.AdType.LOCAL and not self.area_id:
            raise ValidationError({'area': 'Local ad pricing requires an area.'})
        if self.ad_type == self.AdType.MAIN and self.area_id:
            raise ValidationError({'area': 'Main ad pricing must not have an area.'})

    def __str__(self):
        area = self.area.name if self.area_id else 'Main'
        return f'{self.ad_type} - {area} - {self.duration_days} days'


class AdvertisementBooking(TimeStampMixin):
    class CoverageScope(models.TextChoices):
        GLOBAL = 'global', 'Global'
        STATE = 'state', 'State'
        LOCAL = 'local', 'Local'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        CONTACTED = 'contacted', 'Contacted'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    business_name = models.CharField(max_length=150)
    ad_type = models.CharField(max_length=10, choices=AdvertisementPricing.AdType.choices, db_index=True)
    coverage_scope = models.CharField(
        max_length=20,
        choices=CoverageScope.choices,
        default=CoverageScope.GLOBAL,
        db_index=True,
    )
    ad_format = models.CharField(
        max_length=20,
        choices=AdBanner.AdType.choices,
        default=AdBanner.AdType.BANNER,
        db_index=True,
    )
    area = models.ForeignKey(
        AdvertisementArea,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='bookings',
    )
    duration_days = models.PositiveIntegerField()
    quoted_price = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    message = models.TextField(blank=True)
    admin_notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    whatsapp_url = models.TextField(blank=True)

    class Meta:
        db_table = 'advertisement_bookings'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['phone', 'created_at']),
            models.Index(fields=['ad_type', 'created_at']),
        ]

    def clean(self):
        super().clean()
        if self.ad_type == AdvertisementPricing.AdType.LOCAL and not self.area_id:
            raise ValidationError({'area': 'Local booking requires an area.'})

    def __str__(self):
        return f'{self.business_name} ({self.status})'


class Advertiser(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    billing_address = models.TextField(blank=True)
    tax_reference = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)
    conversion_key_hash = models.CharField(max_length=64, blank=True, editable=False)


class AdCampaign(TimeStampMixin):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        ACTIVE = 'active', 'Active'
        PAUSED = 'paused', 'Paused'
        COMPLETED = 'completed', 'Completed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(Advertiser, on_delete=models.PROTECT, related_name='campaigns')
    booking = models.OneToOneField(AdvertisementBooking, null=True, blank=True,
                                   on_delete=models.PROTECT, related_name='campaign')
    name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    start_date = models.DateTimeField(null=True, blank=True)
    end_date = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=3, default='INR')
    contracted_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    require_payment = models.BooleanField(default=True)
    impression_goal = models.PositiveIntegerField(default=0)
    daily_impression_goal = models.PositiveIntegerField(default=0)
    delivered_impressions = models.PositiveBigIntegerField(default=0, editable=False)
    priority = models.PositiveSmallIntegerField(default=0)
    pacing = models.CharField(max_length=10, choices=[('even', 'Even'), ('asap', 'As soon as possible')], default='even')
    languages = models.JSONField(default=list, blank=True)
    categories = models.JSONField(default=list, blank=True)
    excluded_categories = models.JSONField(default=list, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    approved_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='approved_ad_campaigns', editable=False)


class AdCampaignDailyDelivery(models.Model):
    campaign = models.ForeignKey(AdCampaign, on_delete=models.PROTECT, related_name='daily_delivery')
    date = models.DateField()
    impressions = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['campaign', 'date'], name='ad_campaign_day_unique')]


class AdCreativeVariant(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ad = models.ForeignKey(AdBanner, on_delete=models.PROTECT, related_name='variants')
    name = models.CharField(max_length=150)
    status = models.CharField(max_length=12, choices=[('draft', 'Draft'), ('approved', 'Approved'),
                                                    ('rejected', 'Rejected')], default='draft')
    weight = models.PositiveSmallIntegerField(default=1)
    image_url = models.URLField(max_length=1000, blank=True)
    video_url = models.URLField(max_length=1000, blank=True)
    destination_url = models.URLField(max_length=1000, blank=True)
    video_duration_ms = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(weight__gte=1, weight__lte=100),
                                               name='ad_variant_weight_range')]


class AdInvoice(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(AdCampaign, on_delete=models.PROTECT, related_name='invoices')
    number = models.CharField(max_length=100, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    status = models.CharField(max_length=12, choices=[('issued', 'Issued'), ('void', 'Void')], default='issued')
    due_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='ad_invoice_positive')]


class AdPayment(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey(AdInvoice, on_delete=models.PROTECT, related_name='payments')
    reference = models.CharField(max_length=128, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    status = models.CharField(max_length=12, choices=[('recorded', 'Recorded'), ('void', 'Void')], default='recorded')
    method = models.CharField(max_length=20, choices=[('bank_transfer', 'Bank transfer'), ('cash', 'Cash'),
                                                    ('other', 'Other')], default='bank_transfer')
    notes = models.TextField(blank=True)
    void_reason = models.CharField(max_length=500, blank=True)
    recorded_by = models.ForeignKey('accounts.User', null=True, blank=True, on_delete=models.SET_NULL, editable=False)
    provider_verified = models.BooleanField(default=False, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name='ad_payment_positive')]


class AdCampaignAudit(models.Model):
    campaign = models.ForeignKey(AdCampaign, on_delete=models.PROTECT, related_name='audit')
    actor = models.ForeignKey('accounts.User', null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=50)
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)


class AdConversion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    advertiser = models.ForeignKey(Advertiser, on_delete=models.PROTECT, related_name='conversions')
    exposure = models.ForeignKey(AdExposure, on_delete=models.PROTECT, related_name='conversions')
    external_id = models.CharField(max_length=128)
    event_type = models.CharField(max_length=20, choices=[('lead', 'Lead'), ('purchase', 'Purchase'), ('signup', 'Signup')])
    value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default='INR')
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['advertiser', 'external_id'], name='ad_conversion_external_unique')]

from django.db import models

"""
Custom User model and DeviceSession model.

Design decisions:
- UUID PK: safe for distributed systems, no sequential ID enumeration attacks
- Email as login: modern standard, no username needed
- DeviceSession: tracks individual device tokens for targeted logout and
  notification targeting. One user can have multiple active sessions
  (phone + tablet + web).
- FCM token stored on session level, NOT user level — each device
  has its own push token.
"""
import uuid
import logging
from django.db import models
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.utils import timezone
from apps.core.mixins import TimeStampMixin
from .managers import UserManager

logger = logging.getLogger(__name__)


class User(AbstractBaseUser, PermissionsMixin, TimeStampMixin):
    """
    Platform user. Replaces Django's default User completely.
    AUTH_USER_MODEL = 'accounts.User' must be set BEFORE first migration.
    """

    class ThemeChoice(models.TextChoices):
        LIGHT = 'light', 'Light'
        DARK = 'dark', 'Dark'
        SYSTEM = 'system', 'System Default'

    class LanguageChoice(models.TextChoices):
        ENGLISH = 'en', 'English'
        HINDI = 'hi', 'Hindi'
        TELUGU = 'te', 'Telugu'
        TAMIL = 'ta', 'Tamil'
        ARABIC = 'ar', 'Arabic'
        URDU = 'ur', 'Urdu'

    class AdminModule(models.TextChoices):
        ARTICLES = 'articles', 'Articles'
        UGC = 'ugc', 'UGC'

    # ── Identity ──────────────────────────────────────────────────────────────
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text='UUID primary key — never expose sequential IDs.'
    )
    email = models.EmailField(
        unique=True,
        db_index=True,
        max_length=255,
        help_text='Primary login identifier.'
    )
    full_name = models.CharField(max_length=150, blank=True)
    profile_image = models.ImageField(
        upload_to='profiles/%Y/%m/',
        null=True,
        blank=True,
        help_text='Uploaded to S3 via django-storages.'
    )

    # ── Preferences ───────────────────────────────────────────────────────────
    preferred_language = models.CharField(
        max_length=10,
        choices=LanguageChoice.choices,
        default=LanguageChoice.ENGLISH,
    )
    theme = models.CharField(
        max_length=10,
        choices=ThemeChoice.choices,
        default=ThemeChoice.SYSTEM,
    )
    font_size = models.PositiveSmallIntegerField(
        default=16,
        help_text='Font size in sp units (12–24 range enforced in serializer).'
    )

    # ── Roles ─────────────────────────────────────────────────────────────────
    is_contributor = models.BooleanField(
        default=False,
        help_text='Can create blog posts and articles.'
    )
    is_admin = models.BooleanField(
        default=False,
        help_text='Full admin panel access.'
    )
    admin_modules = models.JSONField(
        default=list,
        blank=True,
        help_text='Scoped admin-panel modules granted to non-admin staff.',
    )

    # ── Django internals ──────────────────────────────────────────────────────
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)  # Required for admin panel access

    # ── Lightweight location (last-known from client)
    location_lat = models.FloatField(null=True, blank=True, help_text='Last known latitude from client (approx).')
    location_lon = models.FloatField(null=True, blank=True, help_text='Last known longitude from client (approx).')
    location_city = models.CharField(max_length=100, blank=True, null=True, db_index=True, help_text='Last known city from client.')
    location_state = models.CharField(max_length=100, blank=True, null=True, db_index=True, help_text='Last known state from client.')
    location_country = models.CharField(max_length=100, blank=True, null=True, db_index=True, help_text='Last known country from client.')
    location_district = models.CharField(max_length=100, blank=True, null=True, db_index=True, help_text='Last known district (derived from reverse geocode).')
    location_village = models.CharField(max_length=150, blank=True, null=True, db_index=True, help_text='Last known village/locality (derived from reverse geocode).')
    location_subdistrict = models.CharField(max_length=150, blank=True, null=True, db_index=True, help_text='Last known subdistrict/mandal (derived from reverse geocode).')
    location_source = models.CharField(max_length=50, blank=True, null=True, db_index=True, help_text='Source of the location (client, nominatim, etc).')
    location_updated_at = models.DateTimeField(null=True, blank=True, help_text='When location was last updated by client.')

    canonical_state = models.ForeignKey(
        'locations.State',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='home_users',
        help_text='Most specific canonical home location when state-level only.',
    )
    canonical_district = models.ForeignKey(
        'locations.District',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='home_users',
        help_text='Most specific canonical home location when district-level.',
    )
    canonical_subdistrict = models.ForeignKey(
        'locations.Subdistrict',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='home_users',
        help_text='Most specific canonical home location when subdistrict-level.',
    )
    canonical_village = models.ForeignKey(
        'locations.Village',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='home_users',
        help_text='Most specific canonical home location when village-level.',
    )

    # ── Auth config ───────────────────────────────────────────────────────────
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']

    objects = UserManager()

    class Meta:
        db_table = 'users'
        verbose_name = 'User'
        verbose_name_plural = 'Users'
        indexes = [
            models.Index(fields=['email']),
            models.Index(fields=['is_active', 'created_at']),
            models.Index(fields=['is_contributor']),
            models.Index(fields=['canonical_state']),
            models.Index(fields=['canonical_district']),
            models.Index(fields=['canonical_subdistrict']),
            models.Index(fields=['canonical_village']),
        ]

    def __str__(self):
        return f'{self.email} ({self.full_name})'

    @property
    def display_name(self):
        return self.full_name or self.email.split('@')[0]

    def get_active_sessions(self):
        """Return all active device sessions for this user."""
        return self.device_sessions.filter(is_active=True).order_by('-last_used_at')


class DeviceSession(TimeStampMixin):
    """
    Tracks one authenticated session per device.

    Why this exists:
    - Standard JWT has no server-side session concept — once issued, tokens
      are valid until expiry. This table gives us server-side revocation.
    - Required for: logout from specific device, push notifications to
      specific device, security audit (see all active sessions).
    - On each refresh token use, we update last_used_at and the new
      refresh_token JTI, invalidating the old one at the DB level.
    """

    class DeviceType(models.TextChoices):
        IOS = 'ios', 'iOS'
        ANDROID = 'android', 'Android'
        WEB = 'web', 'Web'
        UNKNOWN = 'unknown', 'Unknown'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='device_sessions',
    )

    # ── Device Identity ───────────────────────────────────────────────────────
    device_id = models.CharField(
        max_length=255,
        db_index=True,
        help_text='Unique device identifier from the client app.'
    )
    device_name = models.CharField(
        max_length=200,
        blank=True,
        help_text='e.g., Samsung Galaxy S21, iPhone 14 Pro'
    )
    device_type = models.CharField(
        max_length=20,
        choices=DeviceType.choices,
        default=DeviceType.UNKNOWN,
    )
    fcm_token = models.TextField(
        blank=True,
        help_text='Firebase Cloud Messaging token for push notifications.'
    )

    # ── Token Tracking ────────────────────────────────────────────────────────
    refresh_token_jti = models.CharField(
        max_length=255,
        db_index=True,
        help_text='JTI claim of the current valid refresh token for this session.'
    )

    # ── Session State ─────────────────────────────────────────────────────────
    is_active = models.BooleanField(default=True, db_index=True)
    last_used_at = models.DateTimeField(default=timezone.now, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)

    class Meta:
        db_table = 'device_sessions'
        verbose_name = 'Device Session'
        verbose_name_plural = 'Device Sessions'
        # One device_id can only have ONE active session per user
        unique_together = [('user', 'device_id')]
        indexes = [
            models.Index(fields=['user', 'is_active']),
            models.Index(fields=['refresh_token_jti']),
            models.Index(fields=['fcm_token']),
        ]

    def __str__(self):
        return f'{self.user.email} — {self.device_name} ({self.device_type})'

    def deactivate(self):
        """Soft-revoke this session. Refresh token becomes invalid."""
        self.is_active = False
        self.save(update_fields=['is_active', 'updated_at'])
        logger.info('Session deactivated: user=%s device=%s', self.user_id, self.device_id)


class UserFollowedLocation(TimeStampMixin):
    class Label(models.TextChoices):
        HOME = 'home', 'Home'
        NATIVE = 'native', 'Native'
        WORK = 'work', 'Work'
        FAVORITE = 'favorite', 'Favorite'
        OTHER = 'other', 'Other'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='followed_locations')
    state = models.ForeignKey('locations.State', on_delete=models.CASCADE, null=True, blank=True, related_name='followed_by_users')
    district = models.ForeignKey('locations.District', on_delete=models.CASCADE, null=True, blank=True, related_name='followed_by_users')
    subdistrict = models.ForeignKey('locations.Subdistrict', on_delete=models.CASCADE, null=True, blank=True, related_name='followed_by_users')
    village = models.ForeignKey('locations.Village', on_delete=models.CASCADE, null=True, blank=True, related_name='followed_by_users')
    label = models.CharField(max_length=20, choices=Label.choices, default=Label.FAVORITE, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    last_used_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = 'user_followed_locations'
        indexes = [
            models.Index(fields=['user', 'is_active', 'updated_at']),
            models.Index(fields=['user', 'label']),
            models.Index(fields=['state']),
            models.Index(fields=['district']),
            models.Index(fields=['subdistrict']),
            models.Index(fields=['village']),
        ]
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(state__isnull=False, district__isnull=True, subdistrict__isnull=True, village__isnull=True)
                    | models.Q(state__isnull=True, district__isnull=False, subdistrict__isnull=True, village__isnull=True)
                    | models.Q(state__isnull=True, district__isnull=True, subdistrict__isnull=False, village__isnull=True)
                    | models.Q(state__isnull=True, district__isnull=True, subdistrict__isnull=True, village__isnull=False)
                ),
                name='user_followed_location_one_target',
            ),
            models.UniqueConstraint(fields=['user', 'state'], condition=models.Q(state__isnull=False), name='uniq_user_follow_state'),
            models.UniqueConstraint(fields=['user', 'district'], condition=models.Q(district__isnull=False), name='uniq_user_follow_district'),
            models.UniqueConstraint(fields=['user', 'subdistrict'], condition=models.Q(subdistrict__isnull=False), name='uniq_user_follow_subdistrict'),
            models.UniqueConstraint(fields=['user', 'village'], condition=models.Q(village__isnull=False), name='uniq_user_follow_village'),
        ]
        ordering = ['-updated_at']

    @property
    def location_type(self) -> str:
        if self.village_id:
            return 'village'
        if self.subdistrict_id:
            return 'subdistrict'
        if self.district_id:
            return 'district'
        if self.state_id:
            return 'state'
        return ''

    @property
    def location_name(self) -> str:
        obj = self.village or self.subdistrict or self.district or self.state
        return getattr(obj, 'name_en', '')

    def __str__(self):
        return f'{self.user_id}:{self.location_type}:{self.location_name}'


class UserRecentLocation(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='recent_locations')
    state = models.ForeignKey('locations.State', on_delete=models.CASCADE, null=True, blank=True, related_name='recent_for_users')
    district = models.ForeignKey('locations.District', on_delete=models.CASCADE, null=True, blank=True, related_name='recent_for_users')
    subdistrict = models.ForeignKey('locations.Subdistrict', on_delete=models.CASCADE, null=True, blank=True, related_name='recent_for_users')
    village = models.ForeignKey('locations.Village', on_delete=models.CASCADE, null=True, blank=True, related_name='recent_for_users')
    used_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = 'user_recent_locations'
        indexes = [
            models.Index(fields=['user', '-used_at']),
            models.Index(fields=['state']),
            models.Index(fields=['district']),
            models.Index(fields=['subdistrict']),
            models.Index(fields=['village']),
        ]
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(state__isnull=False, district__isnull=True, subdistrict__isnull=True, village__isnull=True)
                    | models.Q(state__isnull=True, district__isnull=False, subdistrict__isnull=True, village__isnull=True)
                    | models.Q(state__isnull=True, district__isnull=True, subdistrict__isnull=False, village__isnull=True)
                    | models.Q(state__isnull=True, district__isnull=True, subdistrict__isnull=True, village__isnull=False)
                ),
                name='user_recent_location_one_target',
            ),
            models.UniqueConstraint(fields=['user', 'state'], condition=models.Q(state__isnull=False), name='uniq_user_recent_state'),
            models.UniqueConstraint(fields=['user', 'district'], condition=models.Q(district__isnull=False), name='uniq_user_recent_district'),
            models.UniqueConstraint(fields=['user', 'subdistrict'], condition=models.Q(subdistrict__isnull=False), name='uniq_user_recent_subdistrict'),
            models.UniqueConstraint(fields=['user', 'village'], condition=models.Q(village__isnull=False), name='uniq_user_recent_village'),
        ]
        ordering = ['-used_at']

    @property
    def location_type(self) -> str:
        if self.village_id:
            return 'village'
        if self.subdistrict_id:
            return 'subdistrict'
        if self.district_id:
            return 'district'
        if self.state_id:
            return 'state'
        return ''

    @property
    def location_name(self) -> str:
        obj = self.village or self.subdistrict or self.district or self.state
        return getattr(obj, 'name_en', '')


class PasswordResetToken(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='password_reset_tokens',
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    delivery_channel = models.CharField(max_length=20, default='email')
    destination = models.CharField(max_length=255, blank=True)
    expires_at = models.DateTimeField(db_index=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)
    requested_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)

    class Meta:
        db_table = 'password_reset_tokens'
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['expires_at']),
            models.Index(fields=['used_at']),
        ]
        ordering = ['-created_at']

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_usable(self) -> bool:
        return not self.used_at and not self.is_expired


class AccountDeletionRequest(TimeStampMixin):
    """
    User-initiated account deletion request, reviewed by an admin.

    The row deliberately outlives the account it deletes: `user` is SET_NULL and
    the identifying snapshot is masked once the deletion runs, so there is
    durable proof the request was received and honoured without retaining the
    full personal data of someone who asked to be erased.
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        CANCELLED = 'cancelled', 'Cancelled'

    class Reason(models.TextChoices):
        NO_LONGER_USED = 'no_longer_used', 'No longer using the app'
        PRIVACY = 'privacy', 'Privacy concerns'
        TOO_MANY_NOTIFICATIONS = 'too_many_notifications', 'Too many notifications'
        CONTENT_QUALITY = 'content_quality', 'Content quality'
        ANOTHER_ACCOUNT = 'another_account', 'Using another account'
        OTHER = 'other', 'Other'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='deletion_requests',
    )
    user_identifier = models.CharField(
        max_length=64,
        db_index=True,
        help_text='User UUID snapshot, retained after the account row is anonymised.',
    )
    user_email = models.CharField(
        max_length=255,
        blank=True,
        help_text='Masked once the deletion has been executed.',
    )
    user_full_name = models.CharField(max_length=150, blank=True)

    reason = models.CharField(max_length=32, choices=Reason.choices, default=Reason.OTHER, db_index=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    requested_ip = models.GenericIPAddressField(null=True, blank=True)

    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_deletion_requests',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    admin_notes = models.TextField(blank=True)

    executed_at = models.DateTimeField(null=True, blank=True)
    purge_summary = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'account_deletion_requests'
        verbose_name = 'Account Deletion Request'
        verbose_name_plural = 'Account Deletion Requests'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['user', 'status']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(status='pending'),
                name='uniq_pending_account_deletion_per_user',
            ),
        ]

    def __str__(self):
        return f'{self.user_email or self.user_identifier} [{self.status}]'


class PasswordResetAuditLog(models.Model):
    class Action(models.TextChoices):
        REQUESTED = 'requested', 'Requested'
        VERIFIED = 'verified', 'Verified'
        RESET = 'reset', 'Reset'
        FAILED = 'failed', 'Failed'
        THROTTLED = 'throttled', 'Throttled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='password_reset_audit_logs',
    )
    email = models.EmailField(max_length=255, db_index=True)
    action = models.CharField(max_length=20, choices=Action.choices, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'password_reset_audit_logs'
        indexes = [
            models.Index(fields=['email', 'created_at']),
            models.Index(fields=['action', 'created_at']),
        ]
        ordering = ['-created_at']


class AdminUserActionLog(models.Model):
    class Action(models.TextChoices):
        CREATED = 'created', 'Created'
        ACTIVATED = 'activated', 'Activated'
        DEACTIVATED = 'deactivated', 'Deactivated'
        FORCE_LOGOUT = 'force_logout', 'Force logout'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='admin_action_logs',
    )
    performed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='performed_user_admin_actions',
    )
    action = models.CharField(max_length=24, choices=Action.choices, db_index=True)
    notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'admin_user_action_logs'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['action', 'created_at']),
        ]

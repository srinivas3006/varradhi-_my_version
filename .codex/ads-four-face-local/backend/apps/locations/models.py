import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.text import slugify

from apps.core.mixins import TimeStampMixin


def normalize_location_text(value: str) -> str:
    return ' '.join(str(value or '').strip().casefold().replace('-', ' ').split())


def _slug_from(value: str) -> str:
    slug = slugify(value or '', allow_unicode=True)
    return slug or normalize_location_text(value).replace(' ', '-')


class State(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name_en = models.CharField(max_length=120)
    name_te = models.CharField(max_length=120, blank=True)
    slug = models.SlugField(max_length=140, unique=True, allow_unicode=True)
    code = models.CharField(max_length=20, blank=True, unique=True, null=True)
    lgd_state_code = models.CharField(max_length=30, blank=True, null=True, unique=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)

    class Meta:
        db_table = 'location_states'
        ordering = ['sort_order', 'name_en']
        indexes = [
            models.Index(fields=['is_active', 'sort_order']),
            models.Index(fields=['name_en']),
        ]

    def __str__(self):
        return self.name_en

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _slug_from(self.name_en)
        if self.code == '':
            self.code = None
        if self.lgd_state_code == '':
            self.lgd_state_code = None
        super().save(*args, **kwargs)


class District(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    state = models.ForeignKey(State, on_delete=models.PROTECT, related_name='districts')
    name_en = models.CharField(max_length=150)
    name_te = models.CharField(max_length=150, blank=True)
    slug = models.SlugField(max_length=170, allow_unicode=True)
    code = models.CharField(max_length=30, blank=True, null=True)
    lgd_district_code = models.CharField(max_length=30, blank=True, null=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)

    class Meta:
        db_table = 'location_districts'
        ordering = ['state__sort_order', 'sort_order', 'name_en']
        constraints = [
            models.UniqueConstraint(fields=['state', 'slug'], name='uniq_location_district_state_slug'),
            models.UniqueConstraint(fields=['state', 'code'], condition=Q(code__isnull=False), name='uniq_location_district_state_code'),
        ]
        indexes = [
            models.Index(fields=['state', 'is_active', 'sort_order']),
            models.Index(fields=['state', 'name_en']),
        ]

    def __str__(self):
        return f'{self.name_en}, {self.state.name_en}'

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _slug_from(self.name_en)
        if self.code == '':
            self.code = None
        if self.lgd_district_code == '':
            self.lgd_district_code = None
        super().save(*args, **kwargs)


class Subdistrict(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name='subdistricts')
    name_en = models.CharField(max_length=150)
    name_te = models.CharField(max_length=150, blank=True)
    slug = models.SlugField(max_length=170, allow_unicode=True)
    code = models.CharField(max_length=30, blank=True, null=True)
    lgd_subdistrict_code = models.CharField(max_length=30, blank=True, null=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)

    class Meta:
        db_table = 'location_subdistricts'
        ordering = ['district__state__sort_order', 'district__sort_order', 'sort_order', 'name_en']
        constraints = [
            models.UniqueConstraint(fields=['district', 'slug'], name='uniq_location_subdistrict_district_slug'),
            models.UniqueConstraint(fields=['district', 'code'], condition=Q(code__isnull=False), name='uniq_location_subdistrict_district_code'),
        ]
        indexes = [
            models.Index(fields=['district', 'is_active', 'sort_order']),
            models.Index(fields=['district', 'name_en']),
        ]

    def __str__(self):
        return f'{self.name_en}, {self.district.name_en}'

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _slug_from(self.name_en)
        if self.code == '':
            self.code = None
        if self.lgd_subdistrict_code == '':
            self.lgd_subdistrict_code = None
        super().save(*args, **kwargs)


class Village(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subdistrict = models.ForeignKey(Subdistrict, on_delete=models.PROTECT, related_name='villages')
    name_en = models.CharField(max_length=180)
    name_te = models.CharField(max_length=180, blank=True)
    slug = models.SlugField(max_length=200, allow_unicode=True)
    pincode = models.CharField(max_length=12, blank=True, db_index=True)
    lgd_village_code = models.CharField(max_length=30, blank=True, null=True, db_index=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)

    class Meta:
        db_table = 'location_villages'
        ordering = ['subdistrict__district__state__sort_order', 'subdistrict__district__sort_order', 'subdistrict__sort_order', 'sort_order', 'name_en']
        constraints = [
            models.UniqueConstraint(fields=['subdistrict', 'slug'], name='uniq_location_village_subdistrict_slug'),
        ]
        indexes = [
            models.Index(fields=['subdistrict', 'is_active', 'sort_order']),
            models.Index(fields=['subdistrict', 'name_en']),
            models.Index(fields=['pincode']),
            models.Index(fields=['latitude', 'longitude']),
        ]

    def __str__(self):
        return f'{self.name_en}, {self.subdistrict.name_en}'

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _slug_from(self.name_en)
        if self.lgd_village_code == '':
            self.lgd_village_code = None
        super().save(*args, **kwargs)


class LocationAlias(TimeStampMixin):
    class Language(models.TextChoices):
        ENGLISH = 'en', 'English'
        TELUGU = 'te', 'Telugu'
        UNKNOWN = 'und', 'Unknown'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    state = models.ForeignKey(State, on_delete=models.CASCADE, related_name='aliases', null=True, blank=True)
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name='aliases', null=True, blank=True)
    subdistrict = models.ForeignKey(Subdistrict, on_delete=models.CASCADE, related_name='aliases', null=True, blank=True)
    village = models.ForeignKey(Village, on_delete=models.CASCADE, related_name='aliases', null=True, blank=True)
    alias = models.CharField(max_length=180)
    normalized_alias = models.CharField(max_length=180, db_index=True)
    language = models.CharField(max_length=10, choices=Language.choices, default=Language.UNKNOWN, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'location_aliases'
        ordering = ['normalized_alias']
        constraints = [
            models.CheckConstraint(
                check=(
                    Q(state__isnull=False, district__isnull=True, subdistrict__isnull=True, village__isnull=True)
                    | Q(state__isnull=True, district__isnull=False, subdistrict__isnull=True, village__isnull=True)
                    | Q(state__isnull=True, district__isnull=True, subdistrict__isnull=False, village__isnull=True)
                    | Q(state__isnull=True, district__isnull=True, subdistrict__isnull=True, village__isnull=False)
                ),
                name='location_alias_exactly_one_target',
            ),
            models.UniqueConstraint(fields=['normalized_alias', 'language', 'state'], condition=Q(state__isnull=False), name='uniq_location_alias_state'),
            models.UniqueConstraint(fields=['normalized_alias', 'language', 'district'], condition=Q(district__isnull=False), name='uniq_location_alias_district'),
            models.UniqueConstraint(fields=['normalized_alias', 'language', 'subdistrict'], condition=Q(subdistrict__isnull=False), name='uniq_location_alias_subdistrict'),
            models.UniqueConstraint(fields=['normalized_alias', 'language', 'village'], condition=Q(village__isnull=False), name='uniq_location_alias_village'),
        ]
        indexes = [
            models.Index(fields=['normalized_alias', 'language', 'is_active']),
            models.Index(fields=['state', 'normalized_alias']),
            models.Index(fields=['district', 'normalized_alias']),
            models.Index(fields=['subdistrict', 'normalized_alias']),
            models.Index(fields=['village', 'normalized_alias']),
        ]

    def clean(self):
        super().clean()
        targets = [self.state_id, self.district_id, self.subdistrict_id, self.village_id]
        if sum(1 for target in targets if target) != 1:
            raise ValidationError('Exactly one alias target must be set.')

    def save(self, *args, **kwargs):
        self.normalized_alias = normalize_location_text(self.alias)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.alias


class LocationImportBatch(TimeStampMixin):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'
        DRY_RUN = 'dry_run', 'Dry Run'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_name = models.CharField(max_length=150)
    source_file_name = models.CharField(max_length=255, blank=True)
    total_rows = models.PositiveIntegerField(default=0)
    imported_rows = models.PositiveIntegerField(default=0)
    failed_rows = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    error_summary = models.TextField(blank=True)
    failed_row_details = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='location_import_batches')
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'location_import_batches'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['source_name', 'created_at']),
        ]

    def __str__(self):
        return f'{self.source_name} ({self.status})'

"""Poll system with atomic vote counting and multi-option support."""
import uuid

from django.db import models

from apps.core.mixins import TimeStampMixin, SoftDeleteMixin, SoftDeleteManager


class PollRegion(TimeStampMixin):
    """Reviewed municipality/Assembly boundaries, expressed as canonical localities."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=180)
    kind = models.CharField(max_length=12, choices=[('municipality', 'Municipality / Town'), ('assembly', 'Assembly')])
    state = models.ForeignKey('locations.State', on_delete=models.PROTECT, related_name='poll_regions')
    villages = models.ManyToManyField('locations.Village', related_name='poll_regions', blank=True)
    source = models.CharField(max_length=500, help_text='Verified boundary source / revision.')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [models.UniqueConstraint(fields=['state', 'kind', 'name'], name='unique_poll_region_name')]

    def __str__(self):
        return f'{self.name} ({self.kind})'


class Poll(TimeStampMixin, SoftDeleteMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    question = models.CharField(max_length=500)
    option_a = models.CharField(max_length=200)
    option_b = models.CharField(max_length=200)

    # Legacy denormalized counts for old A/B clients.
    vote_a_count = models.PositiveIntegerField(default=0)
    vote_b_count = models.PositiveIntegerField(default=0)

    article = models.ForeignKey(
        'articles.Article',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='polls',
    )
    is_active = models.BooleanField(default=True, db_index=True)
    coverage_level = models.CharField(max_length=12, default='global', db_index=True,
        choices=[('global', 'Global'), ('state', 'State'), ('district', 'District'),
                 ('mandal', 'Mandal'), ('village', 'Village'),
                 ('municipality', 'Municipality / Town'), ('assembly', 'Assembly')])
    state = models.ForeignKey('locations.State', null=True, blank=True, on_delete=models.PROTECT,
                              related_name='polls')
    district = models.ForeignKey('locations.District', null=True, blank=True, on_delete=models.PROTECT,
                                 related_name='polls')
    subdistrict = models.ForeignKey('locations.Subdistrict', null=True, blank=True,
                                   on_delete=models.PROTECT, related_name='polls')
    village = models.ForeignKey('locations.Village', null=True, blank=True,
                               on_delete=models.PROTECT, related_name='polls')
    region = models.ForeignKey(PollRegion, null=True, blank=True, on_delete=models.PROTECT, related_name='polls')
    ends_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='Poll auto-closes at this datetime. NULL = open indefinitely.',
    )

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        db_table = 'polls'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['is_active', 'created_at']),
            models.Index(fields=['article', 'is_active']),
            models.Index(fields=['coverage_level', 'state', 'district'], name='poll_audience_idx'),
        ]
        constraints = [models.CheckConstraint(condition=((
            models.Q(coverage_level='global', state__isnull=True, district__isnull=True)
            | models.Q(coverage_level='state', state__isnull=False, district__isnull=True)
            | models.Q(coverage_level='district', state__isnull=False, district__isnull=False)
        ) & models.Q(subdistrict__isnull=True, village__isnull=True, region__isnull=True)
            | models.Q(coverage_level='mandal', state__isnull=False, district__isnull=False,
                       subdistrict__isnull=False, village__isnull=True, region__isnull=True)
            | models.Q(coverage_level='village', state__isnull=False, district__isnull=False,
                       subdistrict__isnull=False, village__isnull=False, region__isnull=True)
            | models.Q(coverage_level__in=['municipality', 'assembly'], state__isnull=False,
                       district__isnull=True, subdistrict__isnull=True, village__isnull=True, region__isnull=False)
        ), name='poll_coverage_fields_valid')]

    def clean(self):
        from django.core.exceptions import ValidationError
        super().clean()
        if self.coverage_level == 'global' and (self.state_id or self.district_id):
            raise ValidationError('Global polls must not specify state or district.')
        if self.coverage_level != 'global' and (not self.state_id or not self.state.is_active):
            raise ValidationError({'state': 'An active state is required.'})
        if self.coverage_level == 'state' and self.district_id:
            raise ValidationError({'district': 'State polls must not specify a district.'})
        if self.coverage_level in {'district', 'mandal', 'village'}:
            if not self.district_id or not self.district.is_active:
                raise ValidationError({'district': 'An active district is required.'})
            if self.district.state_id != self.state_id:
                raise ValidationError({'district': 'District must belong to the selected state.'})
        if self.coverage_level in {'mandal', 'village'}:
            if not self.subdistrict_id or not self.subdistrict.is_active:
                raise ValidationError({'subdistrict': 'An active mandal is required.'})
            if self.subdistrict.district_id != self.district_id:
                raise ValidationError({'subdistrict': 'Mandal must belong to the selected district.'})
        if self.coverage_level == 'village':
            if not self.village_id or not self.village.is_active:
                raise ValidationError({'village': 'An active village is required.'})
            if self.village.subdistrict_id != self.subdistrict_id:
                raise ValidationError({'village': 'Village must belong to the selected mandal.'})
        if self.coverage_level in {'municipality', 'assembly'}:
            if not self.region_id or not self.region.is_active:
                raise ValidationError({'region': 'An active mapped region is required.'})
            if self.region.kind != self.coverage_level or self.region.state_id != self.state_id:
                raise ValidationError({'region': 'Region must match the selected coverage and state.'})
            if not self.region.villages.filter(is_active=True, subdistrict__is_active=True,
                    subdistrict__district__is_active=True, subdistrict__district__state_id=self.state_id).exists():
                raise ValidationError({'region': 'Region requires verified active village mappings.'})
        allowed = {
            'global': set(), 'state': {'state'}, 'district': {'state', 'district'},
            'mandal': {'state', 'district', 'subdistrict'},
            'village': {'state', 'district', 'subdistrict', 'village'},
            'municipality': {'state', 'region'}, 'assembly': {'state', 'region'},
        }.get(self.coverage_level)
        if allowed is None:
            raise ValidationError({'coverage_level': 'Invalid coverage level.'})
        for field in {'state', 'district', 'subdistrict', 'village', 'region'} - allowed:
            if getattr(self, field + '_id'):
                raise ValidationError({field: 'Field is not applicable to this coverage.'})

    def __str__(self):
        return self.question[:80]

    @property
    def total_votes(self):
        option_total = sum(getattr(option, 'vote_count', 0) for option in self.options.all())
        return option_total or (self.vote_a_count + self.vote_b_count)

    @property
    def is_expired(self):
        if not self.ends_at:
            return False
        from django.utils import timezone
        return timezone.now() >= self.ends_at

    def get_percentages(self) -> dict:
        total = self.total_votes
        options = list(self.options.all())
        if total == 0:
            if options:
                return {str(option.id): 0 for option in options}
            return {'option_a': 0, 'option_b': 0}
        if options:
            return {
                str(option.id): round((option.vote_count / total) * 100, 1)
                for option in options
            }
        return {
            'option_a': round((self.vote_a_count / total) * 100, 1),
            'option_b': round((self.vote_b_count / total) * 100, 1),
        }


class PollOption(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='options', db_index=True)
    label = models.CharField(max_length=200)
    sort_order = models.PositiveIntegerField(default=0)
    vote_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'poll_options'
        ordering = ['sort_order', 'created_at']
        indexes = [
            models.Index(fields=['poll', 'sort_order']),
        ]

    def __str__(self):
        return self.label


class UserVote(TimeStampMixin):
    """Records one vote per user/device for a poll."""

    class VoteChoice(models.TextChoices):
        OPTION_A = 'a', 'Option A'
        OPTION_B = 'b', 'Option B'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='votes', db_index=True)
    user = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='poll_votes',
        null=True,
        blank=True,
        db_index=True,
    )
    option = models.ForeignKey(
        PollOption,
        on_delete=models.SET_NULL,
        related_name='votes',
        null=True,
        blank=True,
    )
    choice = models.CharField(max_length=64, blank=True)
    voter_key = models.CharField(max_length=128, blank=True, db_index=True)

    class Meta:
        db_table = 'user_votes'
        indexes = [
            models.Index(fields=['poll', 'user']),
            models.Index(fields=['poll', 'voter_key']),
            models.Index(fields=['user', 'created_at']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['poll', 'user'],
                condition=models.Q(user__isnull=False),
                name='unique_poll_user_vote',
            ),
            models.UniqueConstraint(
                fields=['poll', 'voter_key'],
                condition=~models.Q(voter_key=''),
                name='unique_poll_voter_key_vote',
            ),
        ]

    def __str__(self):
        voter = self.user.email if self.user else self.voter_key
        return f'{voter} -> Poll {self.poll_id} -> {self.choice}'

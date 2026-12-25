import uuid

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone


def poster_public_visibility_q(at=None):
    at = at or timezone.now()
    return (
        Q(is_active=True)
        & (Q(starts_at__isnull=True) | Q(starts_at__lte=at))
        & (Q(ends_at__isnull=True) | Q(ends_at__gt=at))
    )


class PosterCategory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    icon = models.CharField(max_length=50, blank=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'poster_categories'
        ordering = ['sort_order', 'name', 'id']
        verbose_name_plural = 'Poster categories'

    def __str__(self):
        return self.name


class Poster(models.Model):
    @transaction.atomic
    def save(self, *args, **kwargs):
        return super().save(*args, **kwargs)

    def get_category_display(self):
        category_name = PosterCategory.objects.filter(slug=self.category).values_list('name', flat=True).first()
        return category_name or self.category.replace('_', ' ').replace('-', ' ').title()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    category = models.SlugField(max_length=50, db_index=True)
    image = models.ImageField(upload_to='posters/%Y/%m/', blank=True)
    image_url = models.TextField(blank=True)
    thumbnail_url = models.TextField(blank=True)
    language = models.CharField(max_length=10, default='te', db_index=True)
    festival_name = models.CharField(max_length=150, blank=True)
    event_date = models.DateField(null=True, blank=True, db_index=True)
    starts_at = models.DateTimeField(null=True, blank=True, db_index=True)
    ends_at = models.DateTimeField(null=True, blank=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'posters'
        ordering = ['sort_order', '-event_date', '-created_at']
        indexes = [
            models.Index(fields=['category', 'language', 'is_active', 'sort_order']),
            models.Index(fields=['is_active', 'sort_order', 'created_at']),
            models.Index(fields=['event_date']),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if not self.image and not (self.image_url or '').strip():
            raise ValidationError({'image_url': 'Provide either an uploaded image or an image URL.'})
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({'ends_at': 'End time must be later than start time.'})

    def is_publicly_visible(self, at=None):
        at = at or timezone.now()
        return bool(
            self.is_active
            and (self.starts_at is None or self.starts_at <= at)
            and (self.ends_at is None or self.ends_at > at)
        )


class PosterImage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    poster = models.ForeignKey(Poster, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='posters/%Y/%m/', blank=True)
    image_url = models.TextField(blank=True)
    caption = models.CharField(max_length=255, blank=True)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'poster_images'
        ordering = ['sort_order', 'created_at', 'id']
        indexes = [
            models.Index(fields=['poster', 'is_active', 'sort_order']),
        ]

    def __str__(self):
        return f'{self.poster_id}: {self.sort_order}'

    def clean(self):
        super().clean()
        if not self.image and not (self.image_url or '').strip():
            raise ValidationError({'image_url': 'Provide either an uploaded image or an image URL.'})

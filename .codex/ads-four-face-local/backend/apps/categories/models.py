"""
Category taxonomy for news and blog content.

Design decisions:
- name_translations JSONB: stores all language variants in one column
  instead of a separate CategoryTranslation table — simpler queries,
  no JOIN needed for language switching.
- GIN index on name_translations: fast lookup by any language key.
- sort_order: admin-controlled display ordering without re-sorting in app.
"""
import uuid
import json
from django.db import models
from django.contrib.postgres.fields import ArrayField
from apps.core.mixins import TimeStampMixin, SoftDeleteMixin, SoftDeleteManager


class Category(TimeStampMixin, SoftDeleteMixin):

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(
        max_length=100,
        unique=True,
        help_text='English display name — canonical identifier.'
    )
    slug = models.SlugField(
        max_length=120,
        unique=True,
        db_index=True,
        help_text='URL-safe identifier. Auto-generated from name.'
    )
    name_translations = models.JSONField(
        default=dict,
        blank=True,
        help_text='{"hi": "खेल", "te": "క్రీడలు", "ar": "رياضة"}'
    )
    description = models.TextField(blank=True)
    icon_url = models.URLField(
        max_length=500,
        blank=True,
        help_text='S3/CDN URL for category icon in mobile app.'
    )
    color_hex = models.CharField(
        max_length=7,
        default='#1A237E',
        help_text='Hex color for category badge in app UI.'
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0,
        db_index=True,
        help_text='Lower = shown first in category list.'
    )
    is_active = models.BooleanField(default=True, db_index=True)

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        db_table = 'categories'
        verbose_name = 'Category'
        verbose_name_plural = 'Categories'
        ordering = ['sort_order', 'name']
        indexes = [
            # GIN index on JSONB for fast language-specific lookups
            models.Index(
                fields=['name_translations'],
                name='category_translations_gin_idx',
            ),
            models.Index(fields=['is_active', 'sort_order']),
        ]

    def __str__(self):
        return self.name

    def get_name_for_language(self, lang_code: str) -> str:
        """Return translated name or fall back to English."""
        translations = self.name_translations or {}
        if isinstance(translations, str):
            try:
                parsed = json.loads(translations)
            except (TypeError, ValueError):
                parsed = {}
            translations = parsed if isinstance(parsed, dict) else {}
        if not isinstance(translations, dict):
            return self.name
        return translations.get(lang_code, self.name)

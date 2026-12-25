"""
SearchLog captures every search query.

Why store search logs:
1. Admin dashboard shows trending keywords — editorial insight.
2. Frequency data drives autocomplete suggestions (future).
3. Zero-result queries tell you what content gaps exist.

Anonymized after 90 days (GDPR compliance) via Celery task.
"""
import uuid
from django.db import models
from apps.core.mixins import TimeStampMixin


class SearchLog(TimeStampMixin):

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    keyword = models.CharField(
        max_length=500,
        db_index=True,
        help_text='The search query exactly as entered by the user.'
    )
    # NULL for guest users — still logged for analytics
    user = models.ForeignKey(
        'accounts.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='search_logs',
        db_index=True,
    )
    result_count = models.PositiveIntegerField(
        default=0,
        help_text='Number of results returned. 0 = zero-result query.'
    )
    # Anonymization — user_id cleared after 90 days, keyword kept for analytics
    is_anonymized = models.BooleanField(default=False, db_index=True)

    # Language of the search context
    language = models.CharField(max_length=10, default='en')

    class Meta:
        db_table = 'search_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['keyword', 'created_at']),
            models.Index(fields=['is_anonymized', 'created_at']),
            models.Index(fields=['result_count', 'created_at']),
        ]

    def __str__(self):
        return f'"{self.keyword}" — {self.result_count} results'
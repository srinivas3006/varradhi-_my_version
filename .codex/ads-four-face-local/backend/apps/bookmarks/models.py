"""
User bookmarks.

Simple join table: User ↔ Article.
unique_together at DB level prevents duplicate bookmarks.
Soft delete NOT used here — bookmark deletion is intentional user action.
"""
import uuid
from django.db import models
from apps.core.mixins import TimeStampMixin
from django.core.cache import cache


class Bookmark(TimeStampMixin):

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        'accounts.User',
        on_delete=models.CASCADE,
        related_name='bookmarks',
        db_index=True,
    )
    article = models.ForeignKey(
        'articles.Article',
        on_delete=models.CASCADE,
        related_name='bookmarked_by',
        db_index=True,
    )

    class Meta:
        db_table = 'bookmarks'
        unique_together = [('user', 'article')]
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['user', 'article']),
        ]

    def __str__(self):
        return f'{self.user.email} → {self.article.slug}'

    def save(self, *args, **kwargs):
        # Invalidate user recommendations cache when bookmarks change
        cache_key = f'user_recommendations:{self.user_id}'
        try:
            cache.delete(cache_key)
        except Exception:
            pass
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        cache_key = f'user_recommendations:{self.user_id}'
        try:
            cache.delete(cache_key)
        except Exception:
            pass
        return super().delete(*args, **kwargs)
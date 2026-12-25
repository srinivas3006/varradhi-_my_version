import uuid

from django.db import models, transaction

from apps.core.mixins import TimeStampMixin


class Quote(TimeStampMixin):
    @transaction.atomic
    def save(self, *args, **kwargs):
        return super().save(*args, **kwargs)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    text = models.TextField()
    author = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'quotes'
        ordering = ['-created_at']

    def __str__(self):
        return self.text[:60]

"""
Reusable model mixins. Applied at the model level — inherit freely.
"""
import uuid
from django.db import models


class UUIDMixin(models.Model):
    """Replace auto-increment PK with UUID. Safe for distributed systems."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampMixin(models.Model):
    """Audit trail — every model should track creation and updates."""
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteMixin(models.Model):
    """
    Permanent delete behavior for models that historically supported soft delete.
    The deleted_at column remains for existing data and backwards-compatible queries,
    but new delete calls remove rows from the database.
    """
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    def delete(self, using=None, keep_parents=False):
        return super().delete(using=using, keep_parents=keep_parents)

    def hard_delete(self):
        """Backward-compatible alias for permanent removal."""
        return super().delete()

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    class Meta:
        abstract = True


class SoftDeleteManager(models.Manager):
    """Default manager that hides legacy soft-deleted records."""
    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class AllObjectsManager(models.Manager):
    """Bypasses the legacy soft-delete filter."""
    def get_queryset(self):
        return super().get_queryset()

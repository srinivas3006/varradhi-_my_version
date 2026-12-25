import uuid

from django.db import models

from apps.core.mixins import TimeStampMixin


class CMSPage(TimeStampMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, db_index=True)
    content = models.TextField()
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = 'cms_pages'
        ordering = ['title']

    def __str__(self):
        return self.title

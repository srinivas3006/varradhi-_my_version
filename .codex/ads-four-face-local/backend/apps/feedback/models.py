import uuid

from django.conf import settings
from django.db import models

from apps.core.mixins import TimeStampMixin


class Feedback(TimeStampMixin):
    class Type(models.TextChoices):
        GENERAL = 'general', 'General'
        BUG = 'bug', 'Bug'
        SUGGESTION = 'suggestion', 'Suggestion'
        CONTENT_REPORT = 'content_report', 'Content report'
        AD_REPORT = 'ad_report', 'Ad report'
        ACCOUNT = 'account', 'Account'

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In progress'
        RESOLVED = 'resolved', 'Resolved'
        CLOSED = 'closed', 'Closed'
        REJECTED = 'rejected', 'Rejected'

    class ContentType(models.TextChoices):
        ARTICLE = 'article', 'Article'
        UGC = 'ugc', 'Citizen News'
        AD = 'ad', 'Advertisement'
        POSTER = 'poster', 'Poster'
        QUOTE = 'quote', 'Quote'
        POLL = 'poll', 'Poll'
        VIDEO = 'video', 'Video'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name='feedback_items')
    device_id = models.CharField(max_length=255, blank=True, db_index=True)
    type = models.CharField(max_length=20, choices=Type.choices, default=Type.GENERAL)
    subject = models.CharField(max_length=200)
    message = models.TextField(max_length=2000)
    content_type = models.CharField(max_length=20, choices=ContentType.choices, blank=True)
    content_id = models.UUIDField(null=True, blank=True)
    app_version = models.CharField(max_length=50, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    admin_notes = models.TextField(max_length=2000, blank=True)
    admin_reply = models.TextField(max_length=2000, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='resolved_feedback_items')
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'feedback'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['status', 'created_at'], name='feedback_status_created_idx'),
            models.Index(fields=['type', 'created_at'], name='feedback_type_created_idx'),
            models.Index(fields=['content_type', 'content_id'], name='feedback_content_idx'),
        ]

    def __str__(self):
        return f'{self.subject} [{self.status}]'

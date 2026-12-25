"""
Celery tasks for search logging and GDPR anonymization.
"""
import logging
from celery import shared_task
from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)


@shared_task(
    name='apps.search.tasks.log_search_query',
    ignore_result=True,          # Don't store result in Redis — fire-and-forget
    max_retries=2,
)
def log_search_query(keyword: str, result_count: int, language: str, user_id: str = None):
    """
    Write search log to DB.
    Runs asynchronously so it NEVER adds latency to the search API response.
    """
    from .models import SearchLog
    try:
        SearchLog.objects.create(
            keyword=keyword,
            result_count=result_count,
            language=language,
            user_id=user_id,
        )
        structured_log(
            'info',
            'search_log_created',
            keyword=keyword,
            result_count=result_count,
            language=language,
            user_id=user_id or '',
        )
    except Exception as exc:
        logger.exception('Failed to log search query "%s": %s', keyword, exc)
        structured_log('error', 'search_log_create_failed', keyword=keyword, error=str(exc))


@shared_task(
    name='apps.search.tasks.anonymize_old_search_logs',
    bind=True,
)
def anonymize_old_search_logs(self):
    """
    GDPR compliance: remove user_id from search logs older than 90 days.
    Keeps the keyword for analytics — removes the personal association.
    Runs nightly via Celery Beat.
    """
    from django.utils import timezone
    from datetime import timedelta
    from .models import SearchLog

    cutoff = timezone.now() - timedelta(days=90)
    updated = SearchLog.objects.filter(
        created_at__lt=cutoff,
        is_anonymized=False,
        user__isnull=False,
    ).update(
        user=None,
        is_anonymized=True,
    )

    logger.info('Anonymized %d search logs older than 90 days.', updated)
    structured_log('info', 'search_logs_anonymized', updated=updated)
    return updated

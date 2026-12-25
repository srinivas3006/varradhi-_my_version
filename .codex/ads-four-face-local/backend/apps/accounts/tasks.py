"""
Celery tasks for the accounts app.
"""
import logging
from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name='apps.accounts.tasks.flush_expired_tokens', bind=True, max_retries=3)
def flush_expired_tokens(self):
    """
    Nightly cleanup of expired JWT tokens from SimpleJWT's blacklist table.
    Without this, the outstanding_tokens table grows forever.
    Runs at 2 AM IST via Celery Beat schedule.
    """
    try:
        from rest_framework_simplejwt.token_blacklist.management.commands import flushexpiredtokens
        from django.core.management import call_command
        call_command('flushexpiredtokens')
        logger.info('Flushed expired JWT tokens successfully.')
    except Exception as exc:
        logger.exception('Failed to flush expired tokens: %s', exc)
        raise self.retry(exc=exc, countdown=60)
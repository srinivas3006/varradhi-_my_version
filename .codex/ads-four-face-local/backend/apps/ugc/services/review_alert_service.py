from urllib.parse import urlencode

from django.conf import settings
from django.db import transaction

from apps.core.utils.logging import structured_log


class UGCReviewAlertService:
    @staticmethod
    def recipients() -> list[str]:
        return [
            email.strip()
            for email in getattr(settings, 'UGC_REVIEW_ALERT_EMAILS', [])
            if email and email.strip()
        ]

    @classmethod
    def enabled(cls) -> bool:
        return bool(getattr(settings, 'UGC_REVIEW_EMAIL_ENABLED', False)) and bool(cls.recipients())

    @classmethod
    def enqueue_for_submission(cls, submission) -> None:
        if not cls.enabled():
            structured_log(
                'info',
                'ugc_review_email_skipped',
                submission_id=str(submission.id),
                reason='disabled_or_no_recipients',
            )
            return

        def enqueue():
            from apps.ugc.tasks import send_ugc_review_alert_email_task

            try:
                send_ugc_review_alert_email_task.delay(str(submission.id))
            except Exception as exc:
                structured_log(
                    'error',
                    'ugc_review_email_enqueue_failed',
                    submission_id=str(submission.id),
                    error=str(exc),
                )

        transaction.on_commit(enqueue)

    @staticmethod
    def review_url(submission_id: str) -> str:
        base_url = (getattr(settings, 'UGC_ADMIN_REVIEW_BASE_URL', '') or '').strip()
        if not base_url:
            return ''
        separator = '&' if '?' in base_url else '?'
        return f'{base_url}{separator}{urlencode({"submission_id": submission_id})}'

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape
import time

from apps.core import metrics
from apps.core.utils.logging import structured_log
from apps.ugc.models import OTPDelivery, UserOTP
from apps.ugc.services.sms_providers import configured_provider_names, get_sms_provider, mask_mobile
from apps.ugc.services.review_alert_service import UGCReviewAlertService


@shared_task(
    name='apps.ugc.tasks.send_otp_sms_task',
    bind=True,
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
)
def send_otp_sms_task(self, delivery_id, otp):
    started = time.monotonic()
    try:
        initial_delivery = OTPDelivery.objects.select_related('otp').get(id=delivery_id)
        provider_names = configured_provider_names()
        if initial_delivery.provider not in provider_names:
            provider_names.insert(0, initial_delivery.provider)

        last_error = ''
        previous_provider = ''
        for provider_name in provider_names:
            if previous_provider:
                metrics.SMS_PROVIDER_FAILOVER_TOTAL.labels(
                    from_provider=previous_provider,
                    to_provider=provider_name,
                ).inc()
                structured_log(
                    'warning',
                    'sms_failover_activated',
                    from_provider=previous_provider,
                    to_provider=provider_name,
                    mobile=mask_mobile(initial_delivery.mobile),
                )
            delivery = _get_or_create_delivery(initial_delivery.otp, initial_delivery.mobile, provider_name)
            result = _attempt_provider_delivery(delivery, otp)
            if result['sent']:
                return result
            last_error = result['error']
            previous_provider = provider_name

        _expire_otp(initial_delivery.otp_id, last_error)
        return {'delivered': False, 'error': last_error}
    except Exception as exc:
        structured_log(
            'error',
            'sms_delivery_task_failure',
            delivery_id=str(delivery_id),
            duration=time.monotonic() - started,
            error=str(exc),
            retry=self.request.retries,
        )
        if self.request.retries >= self.max_retries:
            structured_log(
                'error',
                'sms_dead_letter',
                delivery_id=str(delivery_id),
                error=str(exc),
            )
            raise
        raise self.retry(exc=exc)


def _get_or_create_delivery(otp: UserOTP, mobile: str, provider_name: str) -> OTPDelivery:
    delivery, _created = OTPDelivery.objects.get_or_create(
        otp=otp,
        provider=provider_name,
        defaults={
            'mobile': mobile,
            'status': OTPDelivery.Status.PENDING,
        },
    )
    return delivery


def _attempt_provider_delivery(delivery: OTPDelivery, otp: str) -> dict:
    with transaction.atomic():
        locked = OTPDelivery.objects.select_for_update().select_related('otp').get(id=delivery.id)
        if locked.status in {OTPDelivery.Status.SENT, OTPDelivery.Status.DELIVERED}:
            return {'sent': True, 'provider': locked.provider, 'idempotent': True}
        if locked.attempt_count > 0:
            structured_log(
                'warning',
                'sms_provider_attempt_skipped',
                provider=locked.provider,
                mobile=mask_mobile(locked.mobile),
                delivery_id=str(locked.id),
            )
            return {'sent': False, 'provider': locked.provider, 'error': 'Provider already attempted for this OTP.'}
        locked.status = OTPDelivery.Status.PROCESSING
        locked.attempt_count += 1
        locked.failure_reason = ''
        locked.save(update_fields=['status', 'attempt_count', 'failure_reason', 'updated_at'])

    provider = get_sms_provider(delivery.provider)
    started = time.monotonic()
    try:
        provider_message_id = provider.send_otp(delivery.mobile, otp)
        latency = time.monotonic() - started
        with transaction.atomic():
            locked = OTPDelivery.objects.select_for_update().get(id=delivery.id)
            locked.status = OTPDelivery.Status.SENT
            locked.provider_message_id = provider_message_id or ''
            locked.sent_at = timezone.now()
            locked.failure_reason = ''
            locked.save(update_fields=['status', 'provider_message_id', 'sent_at', 'failure_reason', 'updated_at'])
        metrics.SMS_SENT_TOTAL.labels(provider=delivery.provider).inc()
        metrics.SMS_DELIVERY_LATENCY.labels(provider=delivery.provider).observe(latency)
        structured_log(
            'info',
            'sms_delivery_completed',
            provider=delivery.provider,
            mobile=mask_mobile(delivery.mobile),
            delivery_id=str(delivery.id),
            duration=latency,
        )
        return {'sent': True, 'provider': delivery.provider, 'provider_message_id': provider_message_id}
    except Exception as exc:
        latency = time.monotonic() - started
        with transaction.atomic():
            locked = OTPDelivery.objects.select_for_update().get(id=delivery.id)
            locked.status = OTPDelivery.Status.FAILED
            locked.failure_reason = str(exc)[:1000]
            locked.save(update_fields=['status', 'failure_reason', 'updated_at'])
        metrics.SMS_FAILED_TOTAL.labels(provider=delivery.provider).inc()
        metrics.SMS_DELIVERY_LATENCY.labels(provider=delivery.provider).observe(latency)
        structured_log(
            'error',
            'sms_provider_failed',
            provider=delivery.provider,
            mobile=mask_mobile(delivery.mobile),
            delivery_id=str(delivery.id),
            error=str(exc),
            duration=latency,
        )
        return {'sent': False, 'provider': delivery.provider, 'error': str(exc)}


def _expire_otp(otp_id, reason: str) -> None:
    with transaction.atomic():
        UserOTP.objects.filter(id=otp_id, verified=False).update(expires_at=timezone.now())
        OTPDelivery.objects.filter(otp_id=otp_id, status=OTPDelivery.Status.PENDING).update(
            status=OTPDelivery.Status.EXPIRED,
            failure_reason=reason[:1000],
        )
    structured_log('error', 'otp_delivery_failed_all_providers', otp_id=str(otp_id), error=reason)


@shared_task(
    name='apps.ugc.tasks.send_ugc_review_alert_email_task',
    bind=True,
    max_retries=3,
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
)
def send_ugc_review_alert_email_task(self, submission_id):
    from apps.ugc.models import UserNewsSubmission

    recipients = UGCReviewAlertService.recipients()
    if not bool(getattr(settings, 'UGC_REVIEW_EMAIL_ENABLED', False)) or not recipients:
        structured_log(
            'info',
            'ugc_review_email_task_skipped',
            submission_id=str(submission_id),
            reason='disabled_or_no_recipients',
        )
        return {'sent': False, 'reason': 'disabled_or_no_recipients'}

    submission = (
        UserNewsSubmission.objects
        .select_related('user')
        .filter(id=submission_id)
        .first()
    )
    if not submission:
        structured_log('warning', 'ugc_review_email_submission_missing', submission_id=str(submission_id))
        return {'sent': False, 'reason': 'submission_missing'}

    subject = f'Vaaradhi review needed: {submission.title[:70]}'
    body = _ugc_review_email_body(submission)
    html_body = _ugc_review_email_html_body(submission)
    try:
        message = EmailMultiAlternatives(
            subject,
            body,
            getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@varadhi.local'),
            recipients,
        )
        message.attach_alternative(html_body, 'text/html')
        sent_count = message.send(fail_silently=False)
    except Exception as exc:
        structured_log(
            'error',
            'ugc_review_email_send_failed',
            submission_id=str(submission.id),
            retry=self.request.retries,
            error=str(exc),
        )
        if self.request.retries >= self.max_retries:
            raise
        raise self.retry(exc=exc)

    structured_log(
        'info',
        'ugc_review_email_sent',
        submission_id=str(submission.id),
        recipient_count=len(recipients),
        sent_count=sent_count,
    )
    return {'sent': bool(sent_count), 'sent_count': sent_count, 'recipient_count': len(recipients)}


def _ugc_review_email_body(submission) -> str:
    review_url = UGCReviewAlertService.review_url(str(submission.id))
    reporter_email = getattr(submission.user, 'email', '') if submission.user_id else ''
    location = _submission_location_summary(submission)
    lines = [
        'Vaaradhi Telugu News - UGC review alert',
        '',
        'A citizen news submission is waiting for editorial review.',
        '',
        f'Title: {submission.title}',
        f'Submission ID: {submission.id}',
        f'Status: {submission.status}',
        f'Validation status: {submission.validation_status}',
        f'Category: {submission.category or "-"}',
        f'Language: {submission.language or "-"}',
        f'Media type: {submission.media_type or submission.content_type or "-"}',
        f'Duplicate flagged: {"yes" if submission.duplicate_flagged else "no"}',
        f'Duplicate score: {submission.duplicate_score}',
        '',
        f'Reporter: {reporter_email or "-"}',
        f'Mobile: {submission.mobile}',
        f'Mobile verified: {"yes" if submission.mobile_verified else "no"}',
        f'Location: {location}',
    ]
    if review_url:
        lines.extend(['', f'Review submission: {review_url}'])
    lines.extend([
        '',
        'This alert was sent because this address is configured as a Vaaradhi admin review recipient.',
        'Publisher: Vaaradhi Telugu News',
    ])
    return '\n'.join(lines)


def _submission_location_summary(submission) -> str:
    parts = [
        submission.village,
        submission.subdistrict,
        submission.district,
        submission.state,
        submission.country,
    ]
    location = ', '.join(str(part).strip() for part in parts if str(part or '').strip())
    if submission.location_lat and submission.location_lon:
        coordinates = f'{submission.location_lat}, {submission.location_lon}'
        return f'{location} ({coordinates})' if location else coordinates
    return location or '-'


def _ugc_review_email_html_body(submission) -> str:
    review_url = UGCReviewAlertService.review_url(str(submission.id))
    reporter_email = getattr(submission.user, 'email', '') if submission.user_id else ''
    location = _submission_location_summary(submission)
    review_button = ''
    if review_url:
        review_button = f'''
          <p style="margin:24px 0 8px;">
            <a href="{escape(review_url)}" style="display:inline-block;background:#d71920;color:#ffffff;text-decoration:none;font-weight:700;padding:12px 18px;border-radius:6px;">Review Submission</a>
          </p>
          <p style="margin:0;color:#647084;font-size:13px;word-break:break-all;">{escape(review_url)}</p>
        '''

    rows = [
        ('Submission ID', submission.id),
        ('Status', submission.status),
        ('Validation', submission.validation_status),
        ('Category', submission.category or '-'),
        ('Language', submission.language or '-'),
        ('Media', submission.media_type or submission.content_type or '-'),
        ('Duplicate', f'{"Yes" if submission.duplicate_flagged else "No"} - score {submission.duplicate_score}'),
        ('Reporter', reporter_email or '-'),
        ('Mobile', submission.mobile or '-'),
        ('Mobile verified', 'Yes' if submission.mobile_verified else 'No'),
        ('Location', location),
    ]
    table_rows = ''.join(
        f'''
        <tr>
          <td style="padding:10px 12px;color:#647084;border-bottom:1px solid #edf0f5;width:34%;">{escape(label)}</td>
          <td style="padding:10px 12px;color:#111827;border-bottom:1px solid #edf0f5;font-weight:600;">{escape(value)}</td>
        </tr>
        '''
        for label, value in rows
    )

    description = submission.description or 'No description provided.'
    return f'''<!doctype html>
<html>
  <body style="margin:0;padding:0;background:#f6f7fb;font-family:Arial,Helvetica,sans-serif;color:#111827;">
    <div style="max-width:640px;margin:0 auto;padding:24px 14px;">
      <div style="background:#ffffff;border:1px solid #e5e9f0;border-radius:10px;overflow:hidden;">
        <div style="background:#d71920;color:#ffffff;padding:18px 22px;">
          <div style="font-size:13px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;">Vaaradhi Telugu News</div>
          <h1 style="margin:8px 0 0;font-size:22px;line-height:1.3;">Citizen news needs review</h1>
        </div>
        <div style="padding:22px;">
          <p style="margin:0 0 14px;color:#475569;">A new user-submitted news item is waiting for editorial review.</p>
          <h2 style="margin:0 0 8px;font-size:20px;line-height:1.35;color:#111827;">{escape(submission.title)}</h2>
          <p style="margin:0 0 18px;color:#334155;line-height:1.55;">{escape(description)}</p>
          {review_button}
          <table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;margin-top:20px;border:1px solid #edf0f5;border-radius:8px;overflow:hidden;">
            {table_rows}
          </table>
          <p style="margin:22px 0 0;color:#647084;font-size:13px;line-height:1.5;">
            This alert was sent because this email address is configured as a Vaaradhi admin review recipient.
          </p>
        </div>
      </div>
      <p style="text-align:center;color:#647084;font-size:12px;margin:14px 0 0;">
        Publisher: Vaaradhi Telugu News · vaaradhinewsapp@gmail.com · +91 78424 94427
      </p>
    </div>
  </body>
</html>'''


@shared_task(name='apps.ugc.tasks.cleanup_expired_otps_task')
def cleanup_expired_otps_task():
    from apps.ugc.services.otp_service import OTPService

    return {
        'otps_deleted': OTPService.cleanup_expired_otps(),
        'deliveries_deleted': OTPService.cleanup_expired_deliveries(),
    }


@shared_task(name='apps.ugc.tasks.process_ugc_media', bind=True, max_retries=3, default_retry_delay=60, soft_time_limit=240, time_limit=300)
def process_ugc_media(self, submission_id):
    from apps.ugc.services.media_processing_service import MediaProcessingService

    started = time.monotonic()
    try:
        result = MediaProcessingService.process_submission_media(submission_id)
        structured_log('info', 'celery_task_completed', task='apps.ugc.tasks.process_ugc_media', duration=time.monotonic() - started)
        return result
    except Exception as exc:
        structured_log('error', 'celery_task_failed', task='apps.ugc.tasks.process_ugc_media', duration=time.monotonic() - started, error=str(exc))
        raise

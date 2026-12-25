"""
FCM dispatch Celery tasks.
Handles batch sending, retry logic, invalid token cleanup.
"""
import logging
import json
from celery import shared_task
from django.conf import settings
from django.utils import timezone
from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)

# FCM batch size limit
FCM_BATCH_SIZE = 500

INVALID_FCM_ERROR_CODES = {
    'registration-token-not-registered',
    'invalid-registration-token',
    'messaging/registration-token-not-registered',
    'messaging/invalid-registration-token',
    'not-found',
    'not_registered',
    'notregistered',
    'notfound',
    'unregistered',
}

INVALID_FCM_ERROR_PHRASES = (
    'notregistered',
    'not registered',
    'registration token is not a valid',
    'registration-token-not-registered',
    'invalid-registration-token',
    'requested entity was not found',
    'entity was not found',
    'unregistered',
)


def _normalize_fcm_error_code(exc: Exception | None) -> str:
    if not exc:
        return ''
    code = getattr(exc, 'code', '') or getattr(exc, 'error_code', '') or ''
    return str(code).replace('_', '-').lower()


def _is_invalid_fcm_token_exception(exc: Exception | None) -> bool:
    if not exc:
        return False
    code = _normalize_fcm_error_code(exc)
    if code in INVALID_FCM_ERROR_CODES:
        return True
    message = str(exc).replace('_', ' ').replace('-', ' ').lower()
    compact_message = message.replace(' ', '')
    return any(phrase.replace(' ', '') in compact_message for phrase in INVALID_FCM_ERROR_PHRASES)


def _firebase_certificate_credentials(credentials_module):
    """
    Build Firebase credentials from the existing file-path configuration when
    present, otherwise fall back to env JSON for platforms like Render.
    """
    credentials_path = (getattr(settings, 'FIREBASE_CREDENTIALS_PATH', '') or '').strip()
    if credentials_path:
        return credentials_module.Certificate(credentials_path)

    credentials_json = (getattr(settings, 'FIREBASE_CREDENTIALS_JSON', '') or '').strip()
    if credentials_json:
        return credentials_module.Certificate(json.loads(credentials_json))

    return credentials_module.Certificate(credentials_path)


@shared_task(
    name='apps.notifications.tasks.dispatch_notification_task',
    bind=True, max_retries=3, default_retry_delay=30,
)
def dispatch_notification_task(self, notification_id: str):
    """Atomically claim a notification; send at most 500 recipients per task."""
    import firebase_admin
    import firebase_admin.messaging as messaging
    from firebase_admin import credentials
    from django.db import transaction
    from django.db.models import Count, Q
    from apps.accounts.models import User
    from .models import Notification, NotificationLog, GuestDeviceSession, UserNotification
    from .services import NotificationService
    from .publication import PublicationNotificationService as Publications
    from .delivery import prepare_recipients, eligible_delivery_ids

    now = timezone.now()
    claimed = Notification.objects.filter(pk=notification_id, status='pending').filter(
        Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=now),
    ).update(status='processing', claimed_at=now)
    if not claimed:
        return
    notification = Notification.objects.get(pk=notification_id)
    if not Publications.dispatchable(notification):
        notification.deliveries.filter(status__in=['pending', 'failed']).update(
            status='skipped', error_code='content_unavailable_or_expired',
        )
        Notification.objects.filter(pk=notification_id).update(status='cancelled')
        return
    try:
        if not firebase_admin._apps:
            firebase_admin.initialize_app(_firebase_certificate_credentials(credentials))
    except Exception as exc:
        Notification.objects.filter(pk=notification_id).update(
            status='pending' if self.request.retries < self.max_retries else 'failed',
        )
        structured_log('error', 'notification_firebase_init_failed', notification_id=notification_id)
        raise self.retry(exc=exc)
    if not notification.recipients_built:
        if not prepare_recipients(notification):
            Notification.objects.filter(pk=notification_id).update(status='pending')
            Publications.enqueue(notification_id)
            return
        Notification.objects.filter(pk=notification_id).update(recipients_built=True)
    rows = list(notification.deliveries.filter(status='pending').order_by('pk')[:FCM_BATCH_SIZE])
    if not rows and not notification.deliveries.exists():
        Notification.objects.filter(pk=notification_id).update(
            status='no_recipients',
            total_sent=0,
            total_failed=0,
            sent_at=None,
            updated_at=timezone.now(),
        )
        structured_log('info', 'notification_no_recipients_built', notification_id=notification_id)
        return
    # Reserve quota under principal locks across concurrent campaigns.
    with transaction.atomic():
        list(User.objects.select_for_update().filter(pk__in=[r.user_id for r in rows if r.user_id]).order_by('pk'))
        list(GuestDeviceSession.objects.select_for_update().filter(pk__in=[r.guest_device_id for r in rows if r.guest_device_id]).order_by('pk'))
        eligible = set(eligible_delivery_ids(notification, rows)) if Publications.dispatchable(notification) else set()
        notification.deliveries.filter(pk__in=[r.pk for r in rows if r.pk not in eligible]).update(
            status='skipped', error_code='no_longer_eligible',
        )
        notification.deliveries.filter(pk__in=eligible).update(status='processing', updated_at=timezone.now())
    prepared = []
    for row in rows:
        if row.pk not in eligible:
            continue
        try:
            message = NotificationService._build_fcm_message(notification, row.fcm_token)
        except Exception:
            row.status, row.error_code = 'failed', 'message_construction_failed'
            row.attempts += 1
            row.save(update_fields=['status', 'error_code', 'attempts', 'updated_at'])
        else:
            prepared.append((row, message))
    responses = []
    if prepared:
        try:
            responses = list(messaging.send_each([message for _, message in prepared]).responses)
        except Exception:
            # A timeout can follow provider acceptance; never blindly replay it.
            structured_log('error', 'notification_transport_outcome_unknown', notification_id=notification_id)
    invalid_tokens = []
    for index, (row, _) in enumerate(prepared):
        response = responses[index] if index < len(responses) else None
        if response is None:
            row.status, row.error_code = 'unknown', 'transport_outcome_unknown'
        elif response.success:
            row.status, row.error_code = 'success', ''
        elif _is_invalid_fcm_token_exception(response.exception):
            row.status = 'invalid_token'
            row.error_code = _normalize_fcm_error_code(response.exception)[:200]
            invalid_tokens.append(row.fcm_token)
        else:
            row.status = 'failed'
            row.error_code = _normalize_fcm_error_code(response.exception)[:200] or 'provider_rejected'
        row.attempts += 1
        with transaction.atomic():
            row.save(update_fields=['status', 'error_code', 'attempts', 'updated_at'])
            NotificationLog.objects.create(
                notification=notification, device_session_id=row.device_session_id, fcm_token=row.fcm_token,
                status=row.status if row.status != 'unknown' else 'failed',
                error_code=row.error_code, error_message=row.error_code,
            )
            if row.status == 'success' and row.user_id:
                UserNotification.objects.get_or_create(user_id=row.user_id, notification=notification)
    if invalid_tokens and getattr(settings, 'NOTIFICATION_INVALID_TOKEN_CLEANUP_ENABLED', True):
        cleanup_invalid_fcm_tokens(invalid_tokens)
    counts = dict(notification.deliveries.values('status').annotate(n=Count('pk')).values_list('status', 'n'))
    sent = counts.get('success', 0)
    failed = sum(counts.get(key, 0) for key in ['failed', 'invalid_token', 'unknown', 'processing'])
    status = 'pending' if counts.get('pending') else ('partial' if sent and failed else 'failed' if failed else 'sent')
    Notification.objects.filter(pk=notification_id).update(
        status=status, total_sent=sent, total_failed=failed,
        sent_at=timezone.now() if status != 'pending' else None, updated_at=timezone.now(),
    )
    structured_log('info', 'notification_dispatch_complete', notification_id=notification_id,
                   status=status, total_sent=sent, total_failed=failed, unknown=counts.get('unknown', 0))
    if status == 'pending':
        Publications.enqueue(notification_id)


@shared_task(
    name='apps.notifications.tasks.cleanup_invalid_fcm_tokens',
    ignore_result=True,
)
def cleanup_invalid_fcm_tokens(invalid_tokens: list):
    """
    Remove stale FCM tokens from DeviceSession table.
    Called after FCM returns registration-token-not-registered errors.
    Keeps our token list clean — reduces waste on future sends.
    """
    from apps.accounts.models import DeviceSession
    from .models import GuestDeviceSession

    if not invalid_tokens:
        structured_log('info', 'notification_invalid_token_cleanup_skipped', invalid_count=0)
        return 0

    invalid_tokens = list(dict.fromkeys(token for token in invalid_tokens if token))
    if not invalid_tokens:
        structured_log('info', 'notification_invalid_token_cleanup_skipped', invalid_count=0)
        return 0

    user_updated = DeviceSession.objects.filter(
        fcm_token__in=invalid_tokens,
    ).update(fcm_token='')
    guest_updated = GuestDeviceSession.objects.filter(
        fcm_token__in=invalid_tokens,
    ).update(fcm_token='', is_active=False)
    updated = user_updated + guest_updated

    logger.info(
        'Cleaned up %d invalid FCM tokens from %d user sessions and %d guest sessions.',
        len(invalid_tokens), user_updated, guest_updated,
    )
    structured_log(
        'info',
        'notification_invalid_token_cleanup_complete',
        invalid_count=len(invalid_tokens),
        updated=updated,
        user_updated=user_updated,
        guest_updated=guest_updated,
    )
    return updated


@shared_task(
    name='apps.notifications.tasks.send_scheduled_notifications',
    bind=True,
)
def send_scheduled_notifications(self):
    """
    Runs every minute via Celery Beat.
    Dispatches notifications with scheduled_at <= now.
    """
    from django.utils import timezone
    from datetime import timedelta
    from django.db import transaction
    from django.db.models import Q
    from .models import Notification
    from .publication import PublicationNotificationService

    # Longer than the worker's hard time limit. In-flight outcomes are ambiguous.
    cutoff = timezone.now() - timedelta(seconds=max(600, getattr(settings, 'CELERY_TASK_TIME_LIMIT', 300) + 60))
    with transaction.atomic():
        stale = list(Notification.objects.select_for_update(skip_locked=True).filter(
            status='processing', claimed_at__lt=cutoff,
        ).order_by('claimed_at')[:100])
        for notification in stale:
            notification.deliveries.filter(status='processing').update(status='unknown', error_code='worker_interrupted')
            notification.status = 'pending'
            notification.save(update_fields=['status', 'updated_at'])

    due = Notification.objects.filter(
        status=Notification.StatusChoice.PENDING,
    ).filter(Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=timezone.now())).order_by('created_at')[:100]

    count = 0
    for notification in due:
        PublicationNotificationService.enqueue(notification.id)
        logger.info('Dispatched scheduled notification: %s', notification.id)
        count += 1
    structured_log('info', 'notification_scheduled_dispatch_complete', count=count)
    return count

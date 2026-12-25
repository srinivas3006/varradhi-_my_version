"""Quiet-hour and per-recipient delivery-cap calculations."""

from collections.abc import Mapping
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone


def effective_delivery_limits(preference=None):
    """Missing/null limits inherit settings; explicit numbers, including zero, win."""
    result = {}
    for field, setting, fallback in (
        ('max_per_hour', 'NOTIFICATION_DEFAULT_MAX_PER_HOUR', 5),
        ('max_per_day', 'NOTIFICATION_DEFAULT_MAX_PER_DAY', 25),
    ):
        value = preference.get(field) if isinstance(preference, Mapping) else getattr(preference, field, None)
        result[field] = getattr(settings, setting, fallback) if value is None else value
    return result


def is_quiet_now(preference) -> bool:
    if not settings.NOTIFICATION_QUIET_HOURS_ENABLED:
        return False
    if not preference.quiet_hours_start or not preference.quiet_hours_end:
        return False
    try:
        local_time = timezone.now().astimezone(ZoneInfo(preference.timezone or 'Asia/Kolkata')).time()
    except (ZoneInfoNotFoundError, ValueError):
        local_time = timezone.localtime(timezone.now()).time()
    start = preference.quiet_hours_start
    end = preference.quiet_hours_end
    if start == end:
        return False
    if start < end:
        return start <= local_time < end
    return local_time >= start or local_time < end


def apply_delivery_caps(user_ids, preferences, notification=None, *, bypass_caps=False):
    from apps.accounts.models import DeviceSession
    from .models import NotificationDelivery, NotificationLog

    if bypass_caps:
        return [str(user_id) for user_id in user_ids]

    token_rows = list(
        DeviceSession.objects.filter(user_id__in=user_ids, is_active=True, fcm_token__isnull=False)
        .exclude(fcm_token='')
        .values_list('user_id', 'fcm_token')
    )
    tokens_by_user = {}
    token_to_users = {}
    for user_id, token in token_rows:
        user_key = str(user_id)
        tokens_by_user.setdefault(user_key, set()).add(token)
        token_to_users.setdefault(token, set()).add(user_key)
    if not token_to_users:
        return user_ids

    now = timezone.now()
    hour_ago = now - timedelta(hours=1)
    day_ago = now - timedelta(days=1)
    token_counts = {
        row['fcm_token']: row
        for row in NotificationLog.objects.filter(
            fcm_token__in=list(token_to_users),
            status=NotificationLog.DeliveryStatus.SUCCESS,
            created_at__gte=day_ago,
        ).exclude(notification=notification).values('fcm_token').annotate(
            hour_count=Count('notification_id', filter=Q(created_at__gte=hour_ago), distinct=True),
            day_count=Count('notification_id', distinct=True),
        )
    }

    durable_counts = {
        str(row['user_id']): row
        for row in NotificationDelivery.objects.filter(
            user_id__in=user_ids,
            status__in=['success', 'processing', 'unknown'],
            updated_at__gte=day_ago,
        ).exclude(notification=notification).values('user_id').annotate(
            hour_count=Count('notification_id', filter=Q(updated_at__gte=hour_ago), distinct=True),
            day_count=Count('notification_id', distinct=True),
        )
    }
    allowed = []
    for user_id in user_ids:
        pref = preferences.get(str(user_id))
        limits = effective_delivery_limits(pref)
        max_per_hour, max_per_day = limits['max_per_hour'], limits['max_per_day']
        tokens = tokens_by_user.get(str(user_id), set())
        hour_count = max((token_counts.get(token, {}).get('hour_count', 0) for token in tokens), default=0)
        day_count = max((token_counts.get(token, {}).get('day_count', 0) for token in tokens), default=0)
        durable = durable_counts.get(str(user_id), {})
        hour_count = max(hour_count, durable.get('hour_count', 0))
        day_count = max(day_count, durable.get('day_count', 0))
        if max_per_hour == 0 or max_per_day == 0:
            continue
        if max_per_hour and hour_count >= max_per_hour:
            continue
        if max_per_day and day_count >= max_per_day:
            continue
        allowed.append(str(user_id))
    return allowed

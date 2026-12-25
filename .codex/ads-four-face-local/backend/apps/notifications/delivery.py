"""Bounded recipient materialization and delivery accounting for the FCM task."""
import hashlib
from datetime import datetime, time, timedelta
from itertools import islice
from types import SimpleNamespace

from django.db.models import Count
from django.utils import timezone

from apps.accounts.models import DeviceSession
from .models import GuestDeviceSession, NotificationDelivery, NotificationLog
from .delivery_limits import effective_delivery_limits
from .services import HyperlocalNotificationTargetingService as Targeting, NotificationService


def batches(iterator, size=500):
    iterator = iter(iterator)
    while batch := list(islice(iterator, size)):
        yield batch


def installation_allowed(device, notification):
    values = device.preferences or {}
    if not values.get('enabled', True):
        return False
    field = {'article': 'articles', 'poster': 'posters', 'quote': 'quotes', 'ugc': 'ugc'}.get(notification.content_type)
    if field and not values.get(field, True):
        return False
    if notification.notification_type == 'breaking' and not values.get('breaking_news', True):
        return False
    if notification.notification_type == 'local' and not values.get('local_news', True):
        return False
    if values.get('content_language') and notification.content_language and values['content_language'] != notification.content_language:
        return False
    category = (notification.target_data or {}).get('category_target', {}).get('category_slug')
    if category and not values.get(category, True):
        return False
    if category and values.get('category_slugs') and category not in values['category_slugs']:
        return False
    snooze = values.get('snoozed_until')
    if snooze and datetime.fromisoformat(snooze.replace('Z', '+00:00')) > timezone.now():
        return False
    pref = SimpleNamespace(
        quiet_hours_start=time.fromisoformat(values['quiet_hours_start']) if values.get('quiet_hours_start') else None,
        quiet_hours_end=time.fromisoformat(values['quiet_hours_end']) if values.get('quiet_hours_end') else None,
        timezone=values.get('timezone', 'Asia/Kolkata'),
    )
    return not Targeting._is_quiet_now(pref)


def guest_allowed_ids(devices, notification):
    tokens = [device.fcm_token for device in devices]
    now = timezone.now()
    from django.db.models import Q
    counts = {row['fcm_token']: row for row in NotificationLog.objects.filter(
        fcm_token__in=tokens, status='success', created_at__gte=now - timedelta(days=1),
    ).exclude(notification=notification).values('fcm_token').annotate(day=Count('notification_id', distinct=True), hour=Count('notification_id', filter=Q(created_at__gte=now - timedelta(hours=1)), distinct=True))}
    reservations = {row['fcm_token']: row for row in NotificationDelivery.objects.filter(
        fcm_token__in=tokens, status__in=['processing', 'unknown'], created_at__gte=now - timedelta(days=1),
    ).exclude(notification=notification).values('fcm_token').annotate(day=Count('notification_id', distinct=True), hour=Count('notification_id', filter=Q(created_at__gte=now - timedelta(hours=1)), distinct=True))}
    allowed = set()
    bypass_caps = NotificationService.bypasses_delivery_caps(notification)
    for device in devices:
        pref = device.preferences or {}
        count = counts.get(device.fcm_token, {})
        reserved = reservations.get(device.fcm_token, {})
        limits = effective_delivery_limits(pref)
        max_per_hour, max_per_day = limits['max_per_hour'], limits['max_per_day']
        within_caps = (
            count.get('hour', 0) + reserved.get('hour', 0) < max_per_hour
            and count.get('day', 0) + reserved.get('day', 0) < max_per_day
        )
        if installation_allowed(device, notification) and (bypass_caps or within_caps):
            allowed.add(device.pk)
    return allowed


def guest_queryset(notification):
    guests = GuestDeviceSession.objects.filter(is_active=True, owner__isnull=True).exclude(fcm_token='').exclude(fcm_token__in=DeviceSession.objects.filter(is_active=True).exclude(fcm_token='').values('fcm_token'))
    if not NotificationService._should_include_guest_devices(notification):
        return guests.none()
    target = notification.target_data or {}
    if target.get('canonical_location') or target.get('location_target', {}).get('type') not in {None, '', 'all'}:
        guests = NotificationService._apply_guest_location_target(guests, notification)
    if notification.content_type in {'article', 'ugc'}:
        from .publication import PublicationNotificationService as Publications
        guests = guests.filter(Publications.audience_q(Publications.content(notification.content_type, notification.content_id)))
    return guests


def recipient_batches(notification, user_ids=None, include_guests=True, guests=None):
    users = user_ids if user_ids is not None else Targeting.recipient_queryset(notification).order_by('pk').values_list('pk', flat=True).iterator(chunk_size=500)
    for ids in batches(users):
        eligible = Targeting._filter_delivery_limits([str(pk) for pk in ids], notification)
        sessions = DeviceSession.objects.filter(user_id__in=eligible, is_active=True).exclude(fcm_token='').order_by('pk')
        for group in batches(sessions.iterator(chunk_size=500)):
            NotificationService._filter_valid_tokens([s.fcm_token for s in group], notification.pk)
            devices = {device.device_id: device for device in GuestDeviceSession.objects.filter(device_id__in=[s.device_id for s in group])}
            yield [NotificationDelivery(notification=notification, token_hash=hashlib.sha256(s.fcm_token.encode()).hexdigest(), fcm_token=s.fcm_token, user_id=s.user_id, device_session=s)
                   for s in group if NotificationService.is_valid_fcm_token(s.fcm_token) and (s.device_id not in devices or (devices[s.device_id].owner_id == s.user_id and installation_allowed(devices[s.device_id], notification)))]
    if not include_guests:
        return
    guests = guests if guests is not None else guest_queryset(notification).order_by('pk').iterator(chunk_size=500)
    for group in batches(guests):
        allowed = guest_allowed_ids(group, notification)
        yield [NotificationDelivery(notification=notification, token_hash=hashlib.sha256(d.fcm_token.encode()).hexdigest(), fcm_token=d.fcm_token, guest_device=d)
               for d in group if d.pk in allowed and NotificationService.is_valid_fcm_token(d.fcm_token)]


def prepare_recipients(notification):
    cursor = dict(notification.recipient_cursor or {})
    if cursor.get('phase', 'users') == 'users':
        users = Targeting.recipient_queryset(notification).order_by('pk')
        if cursor.get('after'):
            users = users.filter(pk__gt=cursor['after'])
        ids = list(users.values_list('pk', flat=True)[:501])
        for rows in recipient_batches(notification, user_ids=ids[:500], include_guests=False):
            NotificationDelivery.objects.bulk_create(rows, ignore_conflicts=True, batch_size=500)
        if len(ids) > 500:
            notification.recipient_cursor = {'phase': 'users', 'after': str(ids[499])}
            notification.save(update_fields=['recipient_cursor', 'updated_at'])
            return False
        cursor = {'phase': 'guests'}
    guests = guest_queryset(notification).order_by('pk')
    if cursor.get('after'):
        guests = guests.filter(pk__gt=cursor['after'])
    group = list(guests[:501])
    for rows in recipient_batches(notification, user_ids=[], guests=group[:500]):
        NotificationDelivery.objects.bulk_create(rows, ignore_conflicts=True, batch_size=500)
    notification.recipient_cursor = {'phase': 'guests', 'after': str(group[499].pk)} if len(group) > 500 else {'phase': 'complete'}
    notification.save(update_fields=['recipient_cursor', 'updated_at'])
    return len(group) <= 500


def eligible_delivery_ids(notification, rows):
    user_ids = {row.user_id for row in rows if row.user_id}
    ids = Targeting.recipient_queryset(notification).filter(pk__in=user_ids).values_list('pk', flat=True)
    eligible_users = set(Targeting._filter_delivery_limits([str(pk) for pk in ids], notification))
    guest_ids = [row.guest_device_id for row in rows if row.guest_device_id]
    guests = list(guest_queryset(notification).filter(pk__in=guest_ids))
    allowed_guests = guest_allowed_ids(guests, notification)
    sessions = {s.pk: s for s in DeviceSession.objects.filter(pk__in=[row.device_session_id for row in rows], is_active=True)}
    devices = {d.device_id: d for d in GuestDeviceSession.objects.filter(device_id__in=[s.device_id for s in sessions.values()])}
    guest_tokens = {g.pk: g.fcm_token for g in guests}
    result = []
    for row in rows:
        if row.user_id:
            session = sessions.get(row.device_session_id)
            device = devices.get(session.device_id) if session else None
            if session and str(row.user_id) in eligible_users and session.fcm_token == row.fcm_token and (not device or (device.owner_id == row.user_id and installation_allowed(device, notification))):
                result.append(row.pk)
        elif row.guest_device_id in allowed_guests and guest_tokens.get(row.guest_device_id) == row.fcm_token:
            result.append(row.pk)
    return result

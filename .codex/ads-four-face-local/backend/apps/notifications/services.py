"""
Notification service.
Handles FCM token collection, message building, and dispatch.
"""
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.utils.logging import structured_log
from .delivery_limits import apply_delivery_caps, is_quiet_now
from .models import GuestDeviceSession, Notification, NotificationPreference, NotificationSubscription, UserNotification

logger = logging.getLogger(__name__)

FCM_TOKEN_PATTERN = re.compile(r'^[A-Za-z0-9_:\-\.]+$')
INBOX_SYNC_KEY = 'notifications:inbox_sync:{user_id}'
INBOX_SYNC_TTL = 30


class NotificationService:

    DELIVERY_CAP_BYPASS_EVENTS = {
        'submission_pending',
        'ugc_under_review',
        'ugc_approved',
        'ugc_rejected',
    }

    @staticmethod
    def bypasses_delivery_caps(notification: Notification) -> bool:
        return (
            notification.notification_type == Notification.NotificationType.BREAKING
            or notification.event_type in NotificationService.DELIVERY_CAP_BYPASS_EVENTS
        )

    @staticmethod
    @transaction.atomic
    def retry_failed(notification):
        from rest_framework.exceptions import ValidationError
        from .publication import PublicationNotificationService
        notification = Notification.objects.select_for_update().get(pk=notification.pk)
        if notification.status not in {'failed', 'partial', 'sent', 'no_recipients'}:
            raise ValidationError('Only failed, partially sent, or no-recipient notifications can be retried.')
        if not PublicationNotificationService.dispatchable(notification):
            raise ValidationError('Notification content is unavailable or expired.')
        count = notification.deliveries.filter(status='failed', attempts__lt=4).update(status='pending', error_code='')
        if not count and notification.recipients_built and not notification.deliveries.exists() and not notification.logs.exists():
            notification.recipients_built = False
            notification.recipient_cursor = {}
        elif not count and (notification.recipients_built or notification.logs.exists()):
            raise ValidationError('No safely retryable recipients remain.')
        notification.status = 'pending'
        notification.total_sent = 0
        notification.total_failed = 0
        notification.sent_at = None
        notification.save(update_fields=[
            'status',
            'recipients_built',
            'recipient_cursor',
            'total_sent',
            'total_failed',
            'sent_at',
            'updated_at',
        ])
        transaction.on_commit(lambda: PublicationNotificationService.enqueue(notification.pk))
        return notification

    @staticmethod
    def send_notification(notification: Notification) -> None:
        """
        Dispatch a notification via Firebase FCM.
        Called by Celery task — never directly from a view.

        Steps:
        1. Collect FCM tokens based on target_type
        2. Build FCM message payload
        3. Send in batches of 500 (FCM limit per batch)
        4. Log results per device
        5. Update Notification status
        """
        from .tasks import dispatch_notification_task
        def enqueue():
            try:
                dispatch_notification_task.delay(str(notification.pk))
            except Exception:
                # Keep the committed outbox pending; Beat retries broker outages.
                structured_log('error', 'notification_dispatch_enqueue_failed', notification_id=str(notification.pk))
            else:
                structured_log('info', 'notification_dispatch_enqueued', notification_id=str(notification.pk), target_type=notification.target_type)
        transaction.on_commit(enqueue)

    @staticmethod
    def get_inbox_queryset(user):
        NotificationService.sync_user_inbox(user)
        return (
            UserNotification.objects
            .filter(user=user)
            .select_related('notification')
            .order_by('-notification__created_at', '-id')
        )

    @staticmethod
    def sync_user_inbox(user) -> int:
        sync_key = INBOX_SYNC_KEY.format(user_id=user.id)
        if cache.get(sync_key):
            return 0

        from .models import NotificationDelivery
        from .delivery import batches
        ids = NotificationDelivery.objects.filter(
            user=user, status='success',
        ).exclude(notification__user_notifications__user=user).values_list('notification_id', flat=True).distinct()
        count = 0
        for group in batches(ids.iterator(chunk_size=500)):
            UserNotification.objects.bulk_create(
                [UserNotification(user=user, notification_id=pk) for pk in group], ignore_conflicts=True,
            )
            count += len(group)
        # Legacy inbox rows remain readable; do not invent delivery receipts by
        # broadcasting historical campaigns to newly registered accounts.
        ttl = max(1, int(getattr(settings, 'NOTIFICATION_INBOX_SYNC_TTL_SECONDS', INBOX_SYNC_TTL)))
        cache.set(sync_key, True, ttl)
        return count

    @staticmethod
    def unread_count(user) -> int:
        NotificationService.sync_user_inbox(user)
        return UserNotification.objects.filter(user=user, is_read=False).count()

    @staticmethod
    def mark_read(user, user_notification_id):
        try:
            item = UserNotification.objects.select_related('notification').get(id=user_notification_id, user=user)
        except UserNotification.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound('Notification not found.')
        item.mark_read()
        return item

    @staticmethod
    def _notification_targets_user(notification: Notification, user) -> bool:
        if notification.target_type == Notification.TargetType.ALL:
            return True
        if notification.target_type == Notification.TargetType.SINGLE:
            return str(notification.target_data.get('user_id', '')) == str(user.id)
        if notification.target_type == Notification.TargetType.SEGMENT:
            return str(user.id) in {str(item) for item in notification.target_data.get('user_ids', [])}
        return False

    @staticmethod
    def _collect_fcm_tokens(notification: Notification) -> list:
        """
        Resolve the target audience to a list of FCM tokens.
        """
        from .delivery import recipient_batches
        return list(dict.fromkeys(row.fcm_token for batch in recipient_batches(notification) for row in batch))

    @staticmethod
    @transaction.atomic
    def register_guest_device(data: dict) -> GuestDeviceSession:
        from rest_framework.exceptions import ValidationError
        from .devices import DeviceRegistrationService

        DeviceRegistrationService.lock_registration(data['device_id'], data['fcm_token'])
        existing = GuestDeviceSession.objects.select_for_update().filter(device_id=data['device_id']).first()
        if existing:
            DeviceRegistrationService.verify(existing, data.get('installation_secret', ''), data['fcm_token'])
            if existing.owner_id:
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied('Use the authenticated device update endpoint.')
        DeviceRegistrationService.check_token(data['device_id'], data['fcm_token'])

        canonical_payload = None
        if any(key in data for key in ('state_id', 'district_id', 'subdistrict_id', 'village_id')):
            try:
                from apps.accounts.location_profile_service import canonical_payload_from_ids

                canonical_payload = canonical_payload_from_ids(data)
            except Exception as exc:
                raise ValidationError({'location': 'A valid active location is required.'}) from exc

        defaults = {
            'device_name': data.get('device_name', '') or '',
            'device_type': data.get('device_type') or GuestDeviceSession.DeviceType.UNKNOWN,
            'app_version': data.get('app_version', '') or '',
            'fcm_token': data['fcm_token'],
            'location_city': data.get('city'),
            'location_state': data.get('state'),
            'location_country': data.get('country'),
            'location_district': data.get('district'),
            'location_village': data.get('village'),
            'location_subdistrict': data.get('subdistrict'),
            'canonical_state': None,
            'canonical_district': None,
            'canonical_subdistrict': None,
            'canonical_village': None,
            'is_active': True,
            'last_seen_at': timezone.now(),
        }
        if existing:
            # Token rotation must not erase an installation's location/settings.
            for source, target in [('city', 'location_city'), ('state', 'location_state'), ('country', 'location_country'), ('district', 'location_district'), ('village', 'location_village'), ('subdistrict', 'location_subdistrict')]:
                if source not in data:
                    defaults[target] = getattr(existing, target)
            if not any(key in data for key in ('state_id', 'district_id', 'subdistrict_id', 'village_id')):
                for field in ('canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village'):
                    defaults[field] = getattr(existing, field)
        from apps.accounts.location_profile_service import location_text_updates

        previous = vars(existing) if existing else {}
        defaults.update(location_text_updates(previous, data))
        if canonical_payload is not None:
            # IDs are authoritative; never retain text from the previous hierarchy.
            defaults.update({
                'location_' + field: value or None
                for field, value in canonical_payload.as_text().items()
            })
            defaults.update({
                'canonical_' + field: getattr(canonical_payload, field)
                for field in ('state', 'district', 'subdistrict', 'village')
            })
            defaults['location_city'] = data.get('city') or None
        preferences = dict(existing.preferences if existing else {})
        # Installation registration cannot overwrite server-managed delivery caps.
        preferences.update({key: value for key, value in data.get('preferences', {}).items()
                            if key not in {'max_per_hour', 'max_per_day'}})
        defaults['preferences'] = preferences

        guest_device, _created = GuestDeviceSession.objects.update_or_create(
            device_id=data['device_id'],
            defaults=defaults,
        )
        DeviceRegistrationService.issue_secret(guest_device)
        return guest_device

    @staticmethod
    def _should_include_guest_devices(notification: Notification) -> bool:
        if notification.target_type == Notification.TargetType.ALL:
            return True

        target_data = notification.target_data or {}
        target_scope = target_data.get('target_scope')
        if target_scope == NotificationTargetingService.TARGET_SCOPE_LOCATION:
            return True
        if target_scope == NotificationTargetingService.TARGET_SCOPE_CATEGORY_LOCATION:
            return False

        location_target = target_data.get('location_target') or {}
        category_target = target_data.get('category_target') or {}
        location_type = location_target.get('type') or ''
        return bool(location_type and location_type != NotificationTargetingService.TARGET_ALL and not any(category_target.values()))

    @staticmethod
    def _collect_guest_fcm_tokens(notification: Notification) -> list:
        from .delivery import batches, guest_allowed_ids, guest_queryset

        tokens = []
        for group in batches(guest_queryset(notification).order_by('pk').iterator(chunk_size=500), 500):
            allowed = guest_allowed_ids(group, notification)
            tokens.extend(device.fcm_token for device in group if device.pk in allowed)
        return list(dict.fromkeys(tokens))

    @staticmethod
    def _apply_guest_location_target(queryset, notification: Notification):
        target_data = notification.target_data or {}
        canonical = target_data.get('canonical_location') or {}
        location_target = target_data.get('location_target') or {}

        canonical_q = NotificationService._guest_canonical_location_q(
            canonical.get('type') or '',
            canonical.get('id') or '',
        )
        legacy_q = NotificationService._guest_legacy_location_q(location_target)

        if canonical_q and legacy_q:
            return queryset.filter(canonical_q | legacy_q)
        if canonical_q:
            return queryset.filter(canonical_q)
        if legacy_q:
            return queryset.filter(legacy_q)
        return queryset.none()

    @staticmethod
    def _guest_canonical_location_q(location_type: str, location_id: str) -> Q | None:
        if not location_type or not location_id:
            return None
        if location_type == 'village':
            return Q(canonical_village_id=location_id)
        if location_type == 'subdistrict':
            return Q(canonical_subdistrict_id=location_id) | Q(canonical_village__subdistrict_id=location_id)
        if location_type == 'district':
            return Q(canonical_district_id=location_id) | Q(canonical_subdistrict__district_id=location_id) | Q(canonical_village__subdistrict__district_id=location_id)
        if location_type == 'state':
            return Q(canonical_state_id=location_id) | Q(canonical_district__state_id=location_id) | Q(canonical_subdistrict__district__state_id=location_id) | Q(canonical_village__subdistrict__district__state_id=location_id)
        return None

    @staticmethod
    def _guest_legacy_location_q(location_target: dict) -> Q | None:
        location_type = (location_target.get('type') or '').strip()
        if not location_type or location_type == NotificationTargetingService.TARGET_ALL:
            return None

        state = (location_target.get('state') or '').strip()
        district = (location_target.get('district') or location_target.get('city') or '').strip()
        city = (location_target.get('city') or '').strip()
        village = (location_target.get('village') or '').strip()
        subdistrict = (location_target.get('subdistrict') or '').strip()

        q = Q()
        if state:
            q &= Q(location_state__iexact=state)
        if location_type in {
            NotificationTargetingService.TARGET_DISTRICT,
            NotificationTargetingService.TARGET_CITY,
            NotificationTargetingService.TARGET_VILLAGE,
            NotificationTargetingService.TARGET_SUBDISTRICT,
        } and district:
            q &= Q(location_district__iexact=district)
        if location_type == NotificationTargetingService.TARGET_CITY and city:
            q &= Q(location_city__iexact=city)
        if location_type == NotificationTargetingService.TARGET_SUBDISTRICT and subdistrict:
            q &= Q(location_subdistrict__iexact=subdistrict)
        if location_type == NotificationTargetingService.TARGET_VILLAGE:
            if subdistrict:
                q &= Q(location_subdistrict__iexact=subdistrict)
            if village:
                q &= Q(location_village__iexact=village)
        return q if q.children else None

    @staticmethod
    def is_valid_fcm_token(token: str) -> bool:
        token = (token or '').strip()
        return 20 <= len(token) <= 4096 and bool(FCM_TOKEN_PATTERN.match(token))

    @staticmethod
    def _filter_valid_tokens(tokens: list, notification_id=None) -> list:
        valid = []
        invalid_count = 0
        for token in tokens:
            cleaned = (token or '').strip()
            if NotificationService.is_valid_fcm_token(cleaned):
                valid.append(cleaned)
            else:
                invalid_count += 1
        if invalid_count:
            structured_log('warning', 'notification_invalid_tokens_filtered', notification_id=str(notification_id or ''), invalid_count=invalid_count)
        return valid

    @staticmethod
    def _build_fcm_message(notification: Notification, token: str):
        """
        Build a Firebase messaging.Message object for a single token.
        """
        import firebase_admin.messaging as messaging

        # Notification payload (shown in system tray)
        fcm_notification = messaging.Notification(
            title=notification.title,
            body=notification.body,
            image=notification.image_url or None,
        )

        # Data payload (silently received by Flutter app for deep linking)
        data = {
            'notification_id': str(notification.id),
            'deep_link': notification.deep_link or '',
            'type': notification.target_type,
            'notification_type': notification.event_type or notification.notification_type,
            'delivery_category': notification.notification_type,
            'content_type': notification.content_type,
            'content_id': str(notification.content_id or ''),
            'content_slug': notification.content_slug,
            'schema_version': '2',
        }

        # Android-specific config: high priority for breaking news
        android_config = messaging.AndroidConfig(
            priority='high' if notification.notification_type == 'breaking' else 'normal',
            ttl=max(timedelta(seconds=0), notification.expires_at - timezone.now()) if notification.expires_at else timedelta(hours=24),
            notification=messaging.AndroidNotification(
                sound='default',
                click_action='FLUTTER_NOTIFICATION_CLICK',
            ),
        )

        # APNs (iOS) config
        apns_config = messaging.APNSConfig(
            headers={'apns-expiration': str(int((notification.expires_at or (timezone.now() + timedelta(hours=24))).timestamp()))},
            payload=messaging.APNSPayload(
                aps=messaging.Aps(sound='default'),
            ),
        )

        return messaging.Message(
            notification=fcm_notification,
            data=data,
            token=token,
            android=android_config,
            apns=apns_config,
        )


class UGCReporterNotificationService:
    EVENT_BY_STATUS = {
        'PENDING': 'submission_pending',
        'PENDING_REVIEW': 'submission_pending',
        'UNDER_REVIEW': 'ugc_under_review',
        'FLAGGED': 'ugc_under_review',
        'APPROVED': 'ugc_approved',
        'REJECTED': 'ugc_rejected',
    }
    BODY_BY_STATUS = {
        'PENDING': 'Your citizen news submission was received.',
        'PENDING_REVIEW': 'Your citizen news submission was received and is waiting for review.',
        'UNDER_REVIEW': 'Your citizen news submission is under review.',
        'FLAGGED': 'Your citizen news submission needs additional editorial review.',
        'APPROVED': 'Your citizen news submission was approved.',
        'REJECTED': 'Your citizen news submission was rejected. Open the app for details.',
    }

    @classmethod
    def notify(cls, submission, *, transition_id='', status=''):
        if not getattr(settings, 'ENABLE_NOTIFICATIONS', True):
            return None
        effective_status = status or submission.status
        event_type = cls.EVENT_BY_STATUS.get(effective_status)
        if not event_type:
            return None
        event_suffix = str(transition_id or effective_status).lower()
        notification, created = Notification.objects.get_or_create(
            event_key=f'ugc-reporter:{submission.pk}:{event_suffix}',
            defaults={
                'title': (submission.title or 'Citizen news update')[:200],
                'body': cls.BODY_BY_STATUS[effective_status],
                'notification_type': Notification.NotificationType.ALERT,
                'event_type': event_type,
                'deep_link': f'/ugc/reporter/submissions/{submission.pk}/status/',
                'target_type': Notification.TargetType.SINGLE,
                'target_data': {'user_id': str(submission.user_id)},
                'content_type': 'ugc',
                'content_id': submission.pk,
                'content_language': submission.language or '',
                'expires_at': timezone.now() + timedelta(days=7),
            },
        )
        if created:
            NotificationService.send_notification(notification)
        return notification


class HyperlocalNotificationTargetingService:
    @classmethod
    def resolve_recipient_user_ids(cls, notification: Notification) -> list[str] | None:
        ids = cls.recipient_queryset(notification).values_list('pk', flat=True).iterator(chunk_size=500)
        from itertools import islice
        result = []
        while batch := list(islice(ids, 500)):
            result.extend(cls._filter_delivery_limits([str(pk) for pk in batch], notification))
        return result

    @classmethod
    def recipient_queryset(cls, notification):
        from django.contrib.auth import get_user_model

        if notification.target_type == Notification.TargetType.ALL:
            qs = get_user_model().objects.filter(is_active=True)
        elif notification.target_type == Notification.TargetType.SINGLE:
            user_id = notification.target_data.get('user_id')
            qs = get_user_model().objects.filter(id=user_id, is_active=True) if user_id else get_user_model().objects.none()
        elif notification.target_type == Notification.TargetType.SEGMENT and notification.target_data.get('target_scope'):
            qs = get_user_model().objects.filter(is_active=True)
        elif notification.target_type == Notification.TargetType.SEGMENT:
            user_ids = notification.target_data.get('user_ids', [])
            qs = get_user_model().objects.filter(id__in=user_ids, is_active=True) if user_ids else get_user_model().objects.none()
        else:
            qs = get_user_model().objects.none()

        qs = cls._apply_location_target(qs, notification)
        qs = cls._apply_category_target(qs, notification)
        qs = cls._apply_preferences(qs, notification)
        if (
            notification.content_type in {'article', 'ugc'}
            and notification.event_type not in set(UGCReporterNotificationService.EVENT_BY_STATUS.values())
        ):
            from .publication import PublicationNotificationService
            content = PublicationNotificationService.content(notification.content_type, notification.content_id)
            qs = qs.filter(PublicationNotificationService.audience_q(content)) if content else qs.none()
        return qs.distinct()

    @classmethod
    def target_count(cls, notification: Notification) -> int:
        ids = cls.resolve_recipient_user_ids(notification)
        return len(ids or [])

    @classmethod
    def _apply_location_target(cls, qs, notification: Notification):
        canonical = (notification.target_data or {}).get('canonical_location') or {}
        location_type = canonical.get('type') or ''
        location_id = canonical.get('id') or ''
        if not location_type or not location_id:
            location = (notification.target_data or {}).get('location_target') or {}
            if location.get('type') and location['type'] != 'all':
                for field in ('state', 'district', 'city', 'subdistrict', 'village'):
                    if location.get(field):
                        qs = qs.filter(**{f'location_{field}__iexact': location[field]})
            return qs

        home_q = cls._home_location_q(location_type, location_id)
        followed_ids = cls._location_subscription_user_ids(location_type, location_id)
        return qs.filter(home_q | Q(id__in=followed_ids))

    @staticmethod
    def _home_location_q(location_type: str, location_id: str) -> Q:
        if location_type == 'village':
            return Q(canonical_village_id=location_id)
        if location_type == 'subdistrict':
            return Q(canonical_subdistrict_id=location_id) | Q(canonical_village__subdistrict_id=location_id)
        if location_type == 'district':
            return Q(canonical_district_id=location_id) | Q(canonical_subdistrict__district_id=location_id) | Q(canonical_village__subdistrict__district_id=location_id)
        if location_type == 'state':
            return Q(canonical_state_id=location_id) | Q(canonical_district__state_id=location_id) | Q(canonical_subdistrict__district__state_id=location_id) | Q(canonical_village__subdistrict__district__state_id=location_id)
        return Q(pk__isnull=True)

    @classmethod
    def _location_subscription_user_ids(cls, location_type: str, location_id: str) -> list[str]:
        q = Q()
        if location_type == 'village':
            q = Q(village_id=location_id)
        elif location_type == 'subdistrict':
            q = Q(subdistrict_id=location_id) | Q(village__subdistrict_id=location_id)
        elif location_type == 'district':
            q = Q(district_id=location_id) | Q(subdistrict__district_id=location_id) | Q(village__subdistrict__district_id=location_id)
        elif location_type == 'state':
            q = Q(state_id=location_id) | Q(district__state_id=location_id) | Q(subdistrict__district__state_id=location_id) | Q(village__subdistrict__district__state_id=location_id)
        if not q:
            return []
        explicit = NotificationSubscription.objects.filter(is_active=True, subscription_type=NotificationSubscription.SubscriptionType.LOCATION).filter(q)
        followed = cls._followed_location_user_ids(location_type, location_id)
        return explicit.order_by().values_list('user_id', flat=True).union(followed)

    @staticmethod
    def _followed_location_user_ids(location_type: str, location_id: str) -> list[str]:
        from apps.accounts.models import UserFollowedLocation

        if location_type == 'village':
            q = Q(village_id=location_id)
        elif location_type == 'subdistrict':
            q = Q(subdistrict_id=location_id) | Q(village__subdistrict_id=location_id)
        elif location_type == 'district':
            q = Q(district_id=location_id) | Q(subdistrict__district_id=location_id) | Q(village__subdistrict__district_id=location_id)
        elif location_type == 'state':
            q = Q(state_id=location_id) | Q(district__state_id=location_id) | Q(subdistrict__district__state_id=location_id) | Q(village__subdistrict__district__state_id=location_id)
        else:
            return []
        return UserFollowedLocation.objects.filter(is_active=True).filter(q).order_by().values_list('user_id', flat=True)

    @staticmethod
    def _apply_category_target(qs, notification: Notification):
        category = (notification.target_data or {}).get('category_target') or {}
        category_id = category.get('category_id') or ''
        category_slug = category.get('category_slug') or ''
        if not category_id and not category_slug:
            return qs
        subs = NotificationSubscription.objects.filter(
            is_active=True,
            subscription_type=NotificationSubscription.SubscriptionType.CATEGORY,
        )
        if category_id:
            subs = subs.filter(category_id=category_id)
        elif category_slug:
            subs = subs.filter(category__slug=category_slug)
        # Explicit subscriptions and configured interests are alternatives.
        from apps.analytics.models import UserPreference
        from apps.categories.models import Category
        from django.db.models import Case, When, FloatField, Value
        from django.db.models.fields.json import KeyTextTransform
        from django.db.models.functions import Cast
        slug = category_slug or Category.objects.filter(pk=category_id).values_list('slug', flat=True).first()
        interests = UserPreference.objects.none()
        if slug:
            interests = UserPreference.objects.alias(raw_weight=KeyTextTransform(slug, 'category_weights')).alias(
                weight=Case(
                    When(raw_weight__regex=r'^[+-]?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$', then=Cast('raw_weight', FloatField())),
                    default=Value(0.0), output_field=FloatField(),
                ),
            ).filter(weight__gt=0)
        interest_ids = interests.values('user_id')
        match = Q(id__in=subs.values('user_id')) | Q(id__in=interest_ids)
        if notification.event_key:
            configured = UserPreference.objects.exclude(category_weights={}).values('user_id')
            any_subscription = NotificationSubscription.objects.filter(is_active=True, subscription_type='category').values('user_id')
            match |= ~Q(id__in=configured) & ~Q(id__in=any_subscription)
        return qs.filter(match)

    @classmethod
    def _filter_delivery_limits(cls, user_ids: list[str], notification: Notification) -> list[str]:
        if not user_ids:
            return []
        preferences = {
            str(pref.user_id): pref
            for pref in NotificationPreference.objects.filter(user_id__in=user_ids)
            .only('user_id', 'quiet_hours_start', 'quiet_hours_end', 'timezone', 'max_per_hour', 'max_per_day')
        }
        allowed = []
        quiet_skips = 0
        for user_id in user_ids:
            pref = preferences.get(str(user_id))
            if pref and cls._is_quiet_now(pref):
                quiet_skips += 1
                continue
            allowed.append(str(user_id))
        if not allowed:
            if quiet_skips:
                structured_log('info', 'notification_preference_quiet_hours_skipped', notification_id=str(notification.id or ''), skipped=quiet_skips)
            return []

        capped = cls._apply_delivery_caps(allowed, preferences, notification)
        skipped = len(allowed) - len(capped)
        if quiet_skips or skipped:
            structured_log(
                'info',
                'notification_preference_limits_applied',
                notification_id=str(notification.id or ''),
                quiet_skips=quiet_skips,
                delivery_cap_skips=skipped,
            )
        return capped

    @staticmethod
    def _is_quiet_now(pref: NotificationPreference) -> bool:
        return is_quiet_now(pref)

    @staticmethod
    def _apply_delivery_caps(user_ids: list[str], preferences: dict[str, NotificationPreference], notification=None) -> list[str]:
        return apply_delivery_caps(
            user_ids,
            preferences,
            notification,
            bypass_caps=bool(notification and NotificationService.bypasses_delivery_caps(notification)),
        )

    @staticmethod
    def _apply_preferences(qs, notification: Notification):
        qs = qs.exclude(notification_preference__enabled=False)
        now = timezone.now()
        qs = qs.exclude(notification_preference__snoozed_until__gt=now)
        if notification.content_language:
            qs = qs.filter(Q(notification_preference__isnull=True) | Q(notification_preference__content_language='') | Q(notification_preference__content_language=notification.content_language))
        field = {'article': 'articles', 'poster': 'posters', 'quote': 'quotes', 'ugc': 'ugc'}.get(notification.content_type)
        if field:
            qs = qs.exclude(**{f'notification_preference__{field}': False})
        ntype = notification.notification_type
        if ntype == Notification.NotificationType.BREAKING:
            qs = qs.exclude(notification_preference__breaking_news=False)
        elif ntype == Notification.NotificationType.LOCAL:
            qs = qs.exclude(notification_preference__local_news=False)
        category = (notification.target_data or {}).get('category_target') or {}
        slug = category.get('category_slug', '')
        if not slug and category.get('category_id'):
            from apps.categories.models import Category
            slug = Category.objects.filter(pk=category['category_id']).values_list('slug', flat=True).first()
        if slug in {'sports', 'politics', 'entertainment', 'business'}:
            qs = qs.exclude(**{f'notification_preference__{slug}': False})
        return qs


class NotificationTargetingService:
    TARGET_ALL = 'all'
    TARGET_STATE = 'state'
    TARGET_DISTRICT = 'district'
    TARGET_CITY = 'city'
    TARGET_VILLAGE = 'village'
    TARGET_SUBDISTRICT = 'subdistrict'
    VALID_TARGETS = {
        TARGET_ALL,
        TARGET_STATE,
        TARGET_DISTRICT,
        TARGET_CITY,
        TARGET_VILLAGE,
        TARGET_SUBDISTRICT,
    }
    TARGET_SCOPE_ALL = 'all'
    TARGET_SCOPE_LOCATION = 'location'
    TARGET_SCOPE_CATEGORY = 'category'
    TARGET_SCOPE_CATEGORY_LOCATION = 'category_location'
    VALID_TARGET_SCOPES = {
        TARGET_SCOPE_ALL,
        TARGET_SCOPE_LOCATION,
        TARGET_SCOPE_CATEGORY,
        TARGET_SCOPE_CATEGORY_LOCATION,
    }

    @classmethod
    def resolve_user_ids(
        cls,
        target: str,
        *,
        state: str = '',
        district: str = '',
        city: str = '',
        village: str = '',
        subdistrict: str = '',
    ) -> list[str] | None:
        target = target or cls.TARGET_ALL
        if target == cls.TARGET_ALL:
            return None

        from django.contrib.auth import get_user_model

        queryset = get_user_model().objects.filter(is_active=True)
        state = (state or '').strip()
        district = (district or '').strip()
        city = (city or '').strip()
        village = (village or '').strip()
        subdistrict = (subdistrict or '').strip()

        if state:
            queryset = queryset.filter(location_state__iexact=state)
        if target in {cls.TARGET_DISTRICT, cls.TARGET_CITY, cls.TARGET_VILLAGE, cls.TARGET_SUBDISTRICT} and district:
            queryset = queryset.filter(location_district__iexact=district)
        if target in {cls.TARGET_VILLAGE} and subdistrict:
            queryset = queryset.filter(location_subdistrict__iexact=subdistrict)

        if target == cls.TARGET_STATE:
            queryset = queryset.filter(location_state__iexact=state)
        elif target == cls.TARGET_DISTRICT:
            queryset = queryset.filter(location_district__iexact=district)
        elif target == cls.TARGET_CITY:
            queryset = queryset.filter(location_city__iexact=city)
        elif target == cls.TARGET_VILLAGE:
            queryset = queryset.filter(location_village__iexact=village)
        elif target == cls.TARGET_SUBDISTRICT:
            queryset = queryset.filter(location_subdistrict__iexact=subdistrict)

        return [str(user_id) for user_id in queryset.values_list('id', flat=True)]

    @classmethod
    def resolve_admin_target(
        cls,
        *,
        target_scope: str = TARGET_SCOPE_ALL,
        state: str = '',
        district: str = '',
        city: str = '',
        village: str = '',
        subdistrict: str = '',
        category_slug: str = '',
        category_id: str = '',
        state_id: str = '',
        district_id: str = '',
        subdistrict_id: str = '',
        village_id: str = '',
    ) -> tuple[str, dict]:
        target_scope = target_scope if target_scope in cls.VALID_TARGET_SCOPES else cls.TARGET_SCOPE_ALL
        category_payload = {'category_slug': category_slug or '', 'category_id': str(category_id or '')}
        location_target = cls._location_target_for(
            state=state,
            district=district,
            city=city,
            village=village,
            subdistrict=subdistrict,
        )
        canonical_location = cls._canonical_location_payload(
            state_id=state_id,
            district_id=district_id,
            subdistrict_id=subdistrict_id,
            village_id=village_id,
            state=state,
            district=district,
            village=village,
            subdistrict=subdistrict,
        )
        if canonical_location:
            location_target['canonical'] = canonical_location
        if target_scope == cls.TARGET_SCOPE_ALL:
            return Notification.TargetType.ALL, {}

        user_ids = None
        if target_scope in {cls.TARGET_SCOPE_LOCATION, cls.TARGET_SCOPE_CATEGORY_LOCATION}:
            user_ids = cls.resolve_user_ids(
                location_target['type'],
                state=state,
                district=district,
                city=city,
                village=village,
                subdistrict=subdistrict,
            )
        if target_scope in {cls.TARGET_SCOPE_CATEGORY, cls.TARGET_SCOPE_CATEGORY_LOCATION}:
            category_ids = cls.resolve_category_user_ids(category_slug=category_slug, category_id=category_id)
            if user_ids is None:
                user_ids = category_ids
            else:
                user_ids = [user_id for user_id in user_ids if user_id in set(category_ids)]

        return Notification.TargetType.SEGMENT, {
            'user_ids': user_ids or [],
            'target_scope': target_scope,
            'location_target': location_target,
            'category_target': category_payload,
            **({'canonical_location': canonical_location} if canonical_location else {}),
        }

    @classmethod
    def target_count(cls, **criteria) -> int | None:
        target_type, target_data = cls.resolve_admin_target(**criteria)
        if target_type == Notification.TargetType.ALL:
            return None
        notification = Notification(target_type=target_type, target_data=target_data)
        user_count = HyperlocalNotificationTargetingService.target_count(notification)
        guest_count = 0
        if NotificationService._should_include_guest_devices(notification):
            guest_count = len(NotificationService._collect_guest_fcm_tokens(notification))
        return user_count + guest_count

    @classmethod
    def _canonical_location_payload(
        cls,
        *,
        state_id: str = '',
        district_id: str = '',
        subdistrict_id: str = '',
        village_id: str = '',
        state: str = '',
        district: str = '',
        village: str = '',
        subdistrict: str = '',
    ) -> dict:
        if any([state_id, district_id, subdistrict_id, village_id]):
            try:
                from apps.accounts.location_profile_service import canonical_payload_from_ids

                payload = canonical_payload_from_ids({
                    'state_id': state_id,
                    'district_id': district_id,
                    'subdistrict_id': subdistrict_id,
                    'village_id': village_id,
                })
            except Exception:
                logger.warning('Failed resolving canonical notification target IDs', exc_info=True)
                return {}
            return cls._canonical_location_from_payload(payload)

        if not any([state, district, village, subdistrict]):
            return {}
        try:
            from apps.locations.services.location_resolver_service import LocationResolverService

            result = LocationResolverService().resolve_legacy({
                'state': state,
                'district': district,
                'subdistrict': subdistrict,
                'village': village,
            })
            if result.confidence < 0.9 or not result.matched_location:
                return {}
            return cls._canonical_location_from_resolver_result(result)
        except Exception:
            logger.warning('Failed resolving legacy notification target location', exc_info=True)
            return {}

    @staticmethod
    def _canonical_location_from_payload(payload) -> dict:
        location_type = payload.most_specific_type
        location_id = payload.most_specific_id
        if not location_type or not location_id:
            return {}
        return {'type': location_type, 'id': str(location_id)}

    @staticmethod
    def _canonical_location_from_resolver_result(result) -> dict:
        location = result.matched_location
        if not location:
            return {}
        model_name = location.__class__.__name__.lower()
        type_map = {
            'state': 'state',
            'district': 'district',
            'subdistrict': 'subdistrict',
            'village': 'village',
        }
        location_type = type_map.get(model_name, '')
        if not location_type:
            return {}
        return {'type': location_type, 'id': str(location.id)}

    @classmethod
    def resolve_category_user_ids(cls, *, category_slug: str = '', category_id: str = '') -> list[str]:
        slug = (category_slug or '').strip()
        if not slug and category_id:
            from apps.categories.models import Category

            try:
                category = Category.objects.get(id=category_id)
                slug = category.slug
            except Category.DoesNotExist:
                slug = ''
        if not slug:
            return []
        try:
            from apps.analytics.models import UserPreference

            preferences = UserPreference.objects.filter(category_weights__has_key=slug)
            ids = []
            for preference in preferences.only('user_id', 'category_weights'):
                try:
                    if float((preference.category_weights or {}).get(slug) or 0) > 0:
                        ids.append(str(preference.user_id))
                except (TypeError, ValueError):
                    continue
            return ids
        except Exception:
            logger.warning('Failed resolving category notification recipients', exc_info=True)
            return []

    @classmethod
    def _location_target_for(cls, *, state='', district='', city='', village='', subdistrict='') -> dict:
        state = (state or '').strip()
        district = (district or city or '').strip()
        city = (city or '').strip()
        village = (village or '').strip()
        subdistrict = (subdistrict or '').strip()
        if village:
            target = cls.TARGET_VILLAGE
        elif subdistrict:
            target = cls.TARGET_SUBDISTRICT
        elif city:
            target = cls.TARGET_CITY
        elif district:
            target = cls.TARGET_DISTRICT
        elif state:
            target = cls.TARGET_STATE
        else:
            target = cls.TARGET_ALL
        return {
            'type': target,
            'state': state,
            'district': district,
            'city': city,
            'village': village,
            'subdistrict': subdistrict,
        }


class ApprovalNotificationService:
    @classmethod
    def create_for_article(
        cls,
        *,
        article,
        title: str = '',
        body: str = '',
        notification_type: str = Notification.NotificationType.ALERT,
        target: str = NotificationTargetingService.TARGET_ALL,
        state: str = '',
        district: str = '',
        city: str = '',
        village: str = '',
        subdistrict: str = '',
        created_by=None,
    ) -> Notification:
        from .publication import PublicationNotificationService
        return PublicationNotificationService.record('article', article)

    @classmethod
    def create_for_ugc(
        cls,
        *,
        submission,
        title: str = '',
        body: str = '',
        notification_type: str = Notification.NotificationType.ALERT,
        target: str = NotificationTargetingService.TARGET_ALL,
        state: str = '',
        district: str = '',
        city: str = '',
        village: str = '',
        subdistrict: str = '',
        created_by=None,
    ) -> Notification:
        from .publication import PublicationNotificationService
        return PublicationNotificationService.record('ugc', submission)

    @classmethod
    def _create_and_send(
        cls,
        *,
        title: str,
        body: str,
        notification_type: str,
        target: str,
        state: str,
        district: str,
        city: str,
        village: str,
        subdistrict: str,
        image_url: str,
        deep_link: str,
        created_by,
    ) -> Notification:
        target = target or NotificationTargetingService.TARGET_ALL
        location_target = {
            'type': target,
            'state': state or '',
            'district': district or '',
            'city': city or '',
            'village': village or '',
            'subdistrict': subdistrict or '',
        }
        if target == NotificationTargetingService.TARGET_ALL:
            target_type = Notification.TargetType.ALL
            target_data = {}
        else:
            user_ids = NotificationTargetingService.resolve_user_ids(
                target,
                state=state,
                district=district,
                city=city,
                village=village,
                subdistrict=subdistrict,
            )
            target_type = Notification.TargetType.SEGMENT
            target_data = {'user_ids': user_ids or [], 'location_target': location_target}
            canonical_location = NotificationTargetingService._canonical_location_payload(
                state=state,
                district=district,
                village=village,
                subdistrict=subdistrict,
            )
            if canonical_location:
                location_target['canonical'] = canonical_location
                target_data['canonical_location'] = canonical_location

        notification = Notification.objects.create(
            title=(title or '')[:200],
            body=(body or '')[:500],
            image_url=image_url or '',
            notification_type=notification_type or Notification.NotificationType.ALERT,
            deep_link=deep_link or '',
            target_type=target_type,
            target_data=target_data,
            created_by=created_by if getattr(created_by, 'is_authenticated', True) else None,
        )
        NotificationService.send_notification(notification)
        return notification

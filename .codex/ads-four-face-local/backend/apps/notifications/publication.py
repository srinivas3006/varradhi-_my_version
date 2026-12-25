"""Content adapters and the durable publication outbox (Notification.event_key)."""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.html import strip_tags

from apps.core.utils.logging import structured_log
from .models import Notification


class PublicationNotificationService:
    @staticmethod
    def audience_q(obj):
        if not obj:
            return Q(pk__isnull=True)
        metadata = getattr(obj, 'media_metadata', None) or {}
        level = getattr(obj, 'coverage_level', '') or metadata.get('publication_level', 'global')
        level = str(level).strip().lower()
        if level == 'global':
            return Q()
        fields = ['state'] if level == 'state' else ['state', 'district']
        if level == 'local':
            fields += ['village'] if obj.village or obj.canonical_village_id else ['subdistrict'] if obj.subdistrict or obj.canonical_subdistrict_id else []
        match = Q()
        for field in fields:
            name = getattr(obj, field, '')
            canonical = getattr(obj, f'canonical_{field}', None)
            if not canonical and obj.canonical_village_id:
                village = obj.canonical_village
                canonical = {'village': village, 'subdistrict': village.subdistrict, 'district': village.subdistrict.district, 'state': village.subdistrict.district.state}.get(field)
            legacy_only = Q(canonical_state__isnull=True, canonical_district__isnull=True, canonical_subdistrict__isnull=True, canonical_village__isnull=True)
            if canonical:
                match &= _home_location_q(field, canonical.pk) | (legacy_only & Q(**{f'location_{field}__iexact': canonical.name_en}))
            elif name:
                canonical_name = Q(**{f'canonical_{field}__name_en__iexact': name})
                parents = {'state': ['canonical_district__state', 'canonical_subdistrict__district__state', 'canonical_village__subdistrict__district__state'], 'district': ['canonical_subdistrict__district', 'canonical_village__subdistrict__district'], 'subdistrict': ['canonical_village__subdistrict'], 'village': []}
                for parent in parents[field]:
                    canonical_name |= Q(**{f'{parent}__name_en__iexact': name})
                match &= canonical_name | (legacy_only & Q(**{f'location_{field}__iexact': name}))
            else:
                return Q(pk__isnull=True)
        if level == 'local' and not (getattr(obj, 'village', '') or getattr(obj, 'canonical_village_id', None)):
            if not (getattr(obj, 'subdistrict', '') or getattr(obj, 'canonical_subdistrict_id', None)):
                city = (getattr(obj, 'city', '') or '').strip()
                if city:
                    match &= Q(location_city__iexact=city)
        return match
    @staticmethod
    def content(kind, pk):
        from apps.articles.models import Article
        from apps.posters.models import Poster
        from apps.quotes.models import Quote
        from apps.ugc.models import UserNewsSubmission
        model = {'article': Article, 'poster': Poster, 'quote': Quote, 'ugc': UserNewsSubmission}.get(kind)
        return model.objects.filter(pk=pk).first() if model else None

    @staticmethod
    def visible(kind, obj):
        if not obj:
            return False
        if kind == 'article':
            return obj.status == 'published' and not obj.deleted_at and bool(obj.published_at) and obj.published_at <= timezone.now()
        if kind == 'quote':
            return obj.is_active and bool(obj.text.strip())
        if kind == 'poster':
            if not obj.is_publicly_visible():
                return False
            images = list(obj.images.filter(is_active=True))
            return bool(obj.image or obj.image_url or images) and all(row.image or row.image_url for row in images)
        if kind == 'ugc':
            from apps.ugc.models import UserNewsSubmission as UGC
            from apps.ugc.services.moderation_service import ModerationService
            if obj.status != UGC.Status.APPROVED or not obj.user.is_active:
                return False
            if getattr(getattr(obj.user, 'ugc_profile', None), 'is_blocked_uploader', False):
                return False
            if ModerationService._requires_branded_media(obj):
                return False
            if obj.content_type != UGC.ContentType.TEXT:
                if obj.upload_status != UGC.UploadStatus.READY or obj.validation_status != UGC.ValidationStatus.VALID:
                    return False
                if obj.media_items.exclude(upload_status=UGC.UploadStatus.READY, validation_status=UGC.ValidationStatus.VALID).exists():
                    return False
            reach = (obj.media_metadata or {}).get('publication_level', 'global')
            return reach in {'global', 'state', 'district', 'local'}
        return False

    @classmethod
    def dispatchable(cls, notification):
        if notification.expires_at and notification.expires_at <= timezone.now():
            return False
        if notification.event_type in {
            'submission_pending',
            'ugc_under_review',
            'ugc_approved',
            'ugc_rejected',
        }:
            content = cls.content('ugc', notification.content_id)
            return bool(
                content
                and notification.target_type == Notification.TargetType.SINGLE
                and str((notification.target_data or {}).get('user_id', '')) == str(content.user_id)
            )
        return not notification.content_type or cls.visible(notification.content_type, cls.content(notification.content_type, notification.content_id))

    @staticmethod
    def link(kind, obj):
        if kind not in {'article', 'poster', 'quote', 'ugc'}:
            raise ValueError('Unsupported notification content type.')
        from urllib.parse import quote
        identity = obj.slug if kind == 'article' else str(obj.pk)
        return f'/{kind}/{quote(identity, safe="")}'

    @classmethod
    def record(cls, kind, obj):
        if (
            not getattr(settings, 'ENABLE_NOTIFICATIONS', True)
            or not getattr(settings, 'AUTOMATIC_PUBLICATION_NOTIFICATIONS', True)
            or not cls.visible(kind, obj)
        ):
            return None
        title = getattr(obj, 'title', '') or getattr(obj, 'text', '')
        body = getattr(obj, 'summary', '') or getattr(obj, 'description', '') or getattr(obj, 'text', '') or title
        ntype = 'breaking' if kind == 'article' and obj.is_breaking else 'alert'
        image = getattr(obj, 'thumbnail_url', '') or getattr(obj, 'image_url', '') or ''
        if kind == 'poster' and not image:
            from apps.posters.serializers import PosterSerializer
            images = PosterSerializer(obj).data['images']
            image = images[0]['image_url'] if images else ''
        language = getattr(obj, 'language', '') or ''
        # Quote/UGC have no language field: do not infer one from UI/account locale.
        notification, created = Notification.objects.get_or_create(
            event_key=f'publication:{kind}:{obj.pk}',
            defaults={
                'content_type': kind, 'content_id': obj.pk,
                'content_slug': getattr(obj, 'slug', ''), 'content_language': language,
                'title': strip_tags(title)[:200], 'body': strip_tags(body)[:500],
                'notification_type': ntype, 'image_url': image,
                'event_type': 'citizen_news' if kind == 'ugc' else '',
                'deep_link': cls.link(kind, obj),
                'expires_at': timezone.now() + timedelta(hours=6 if ntype == 'breaking' else 24),
                'target_type': 'all', 'target_data': {'category_target': {'category_id': str(obj.category_id), 'category_slug': obj.category.slug}} if kind == 'article' and obj.category_id else {},
            },
        )
        if created:
            structured_log('info', 'publication_notification_created', notification_id=str(notification.pk), content_type=kind, content_id=str(obj.pk))
            transaction.on_commit(lambda: cls.enqueue(notification.pk))
        elif cls._recover_zero_delivery_notification(notification):
            structured_log('warning', 'publication_notification_zero_delivery_requeued', notification_id=str(notification.pk), content_type=kind, content_id=str(obj.pk))
            transaction.on_commit(lambda: cls.enqueue(notification.pk))
        return notification

    @staticmethod
    def enqueue(pk):
        from .services import NotificationService
        notification = Notification.objects.filter(pk=pk, status='pending').first()
        if notification:
            try:
                NotificationService.send_notification(notification)
            except Exception:
                # The outbox remains recoverable even if Redis is unavailable.
                Notification.objects.filter(pk=pk, status='failed').update(status='pending')
                structured_log('warning', 'publication_notification_enqueue_deferred', notification_id=str(pk))

    @staticmethod
    def _recover_zero_delivery_notification(notification):
        if notification.status not in {'sent', 'no_recipients'}:
            return False
        if notification.total_sent or notification.total_failed:
            return False
        if notification.deliveries.exists() or notification.logs.exists():
            return False
        Notification.objects.filter(pk=notification.pk).update(
            status='pending',
            recipients_built=False,
            recipient_cursor={},
            sent_at=None,
            total_sent=0,
            total_failed=0,
            updated_at=timezone.now(),
        )
        notification.status = 'pending'
        notification.recipients_built = False
        notification.recipient_cursor = {}
        notification.sent_at = None
        notification.total_sent = 0
        notification.total_failed = 0
        return True


def _home_location_q(field, pk):
    from .services import HyperlocalNotificationTargetingService
    return HyperlocalNotificationTargetingService._home_location_q(field, str(pk))

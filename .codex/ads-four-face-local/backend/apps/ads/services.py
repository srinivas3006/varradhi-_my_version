"""
Ad serving and metrics tracking.
"""
import logging
import re
import hashlib
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import F
from django.db import transaction
from django.utils import timezone

from .decision import AdDecisionContext, AdDecisionEngine

logger = logging.getLogger(__name__)

AD_IMPRESSION_KEY = 'ad:{ad_id}:impressions'
AD_CLICK_KEY = 'ad:{ad_id}:clicks'
AD_EVENT_DEDUPE_KEY = 'ads:event:{ad_id}:{event_type}:{actor_hash}'
AD_CACHE_KEY = 'ads:{placement_zone}:active:{location_key}'
AD_EVENT_DEDUPE_TTLS = {
    'impression': 60 * 10,
    'click': 60,
}
AD_CACHE_TTL = 60 * 5   # 5 min — ads rarely change


class AdService:

    @staticmethod
    def live_metrics_for_ads(ads) -> dict[str, dict]:
        """Return persisted plus pending Redis metrics without mutating either store."""
        ads = list(ads)
        keys = []
        for ad in ads:
            keys.extend([
                AD_IMPRESSION_KEY.format(ad_id=ad.id),
                AD_CLICK_KEY.format(ad_id=ad.id),
            ])
        cached = cache.get_many(keys) if keys else {}
        metrics = {}
        for ad in ads:
            impression_key = AD_IMPRESSION_KEY.format(ad_id=ad.id)
            click_key = AD_CLICK_KEY.format(ad_id=ad.id)
            impressions = int(ad.impression_count or 0) + max(0, int(cached.get(impression_key) or 0) - ad.legacy_cache_impressions_imported)
            clicks = int(ad.click_count or 0) + max(0, int(cached.get(click_key) or 0) - ad.legacy_cache_clicks_imported)
            metrics[str(ad.id)] = {
                'impression_count': impressions,
                'click_count': clicks,
                'ctr': round((clicks / impressions) * 100, 2) if impressions else 0.0,
            }
        return metrics

    @classmethod
    def get_active_ads(
        cls,
        placement_zone: str,
        *,
        state: str = '',
        district: str = '',
        city: str = '',
        village: str = '',
        subdistrict: str = '',
        area_id: str = '',
        scope: str = 'main',
        actor_hash: str = '',
        user=None,
        language: str = '',
        category: str = '',
        device_type: str = '',
        tracking_version: int = 1,
        ad_types: list[str] | None = None,
        supports_four_face_3d: bool = False,
    ) -> list:
        """
        Fetch active ads for a placement zone.
        Cached for 5 minutes — ad list rarely changes mid-session.
        """
        from .models import AdBanner

        location = cls._location_payload(
            state=state,
            district=district,
            city=city,
            village=village,
            subdistrict=subdistrict,
            area_id=area_id,
            scope=scope,
        )
        cache_key = AD_CACHE_KEY.format(placement_zone=placement_zone, location_key=cls._location_cache_key(location))
        cached = cache.get(cache_key)
        # Cache broad inventory IDs; reapply host capabilities to current rows
        # before ranking, without fragmenting cache keys by client format sets.
        format_q = models.Q() if ad_types is None else models.Q(ad_type__in=ad_types)
        presentation_q = models.Q(presentation_mode='single_image')
        if supports_four_face_3d and tracking_version == 2:
            presentation_q |= models.Q(presentation_mode='four_faces', ad_type='three_d', face_count=4, variants__isnull=True)
        inventory = AdBanner.objects.select_related('area', 'campaign__advertiser', 'campaign__booking')
        if supports_four_face_3d and tracking_version == 2:
            inventory = inventory.annotate(face_count=models.Count('faces', distinct=True)).prefetch_related('faces')
        inventory = inventory.filter(presentation_q)
        if cached is not None:
            # Never trust cached dates, status, creative or area after inventory changes.
            now = timezone.now()
            cached = list(inventory.filter(
                pk__in=[getattr(ad, 'pk', ad) for ad in cached], placement_zone=placement_zone, is_active=True,
            ).filter(models.Q(start_date__isnull=True) | models.Q(start_date__lte=now))
              .filter(models.Q(end_date__isnull=True) | models.Q(end_date__gte=now))
              .filter(cls._target_q(location)).filter(format_q))
            return AdDecisionEngine.selected_ads(
                cached,
                context=AdDecisionContext(
                    placement_zone=placement_zone,
                    actor_hash=actor_hash or '',
                    user=user,
                    language=language or '',
                    category=category or '',
                    device_type=device_type or '',
                    scope=scope or 'main',
                    location=location,
                    tracking_version=tracking_version,
                ),
            )

        now = timezone.now()
        ads = list(
            inventory
            .filter(
                placement_zone=placement_zone,
                is_active=True,
            )
            .filter(
                models.Q(start_date__isnull=True) | models.Q(start_date__lte=now)
            )
            .filter(
                models.Q(end_date__isnull=True) | models.Q(end_date__gte=now)
            )
            .filter(cls._target_q(location))
            .filter(format_q)
        )

        # Include scheduled inventory IDs; a start-time transition must not wait five minutes.
        inventory_ids = list(AdBanner.objects.filter(placement_zone=placement_zone, is_active=True)
                             .filter(cls._target_q(location)).values_list('pk', flat=True))
        cache.set(cache_key, inventory_ids, AD_CACHE_TTL)
        return AdDecisionEngine.selected_ads(
            ads,
            context=AdDecisionContext(
                placement_zone=placement_zone,
                actor_hash=actor_hash or '',
                user=user,
                language=language or '',
                category=category or '',
                device_type=device_type or '',
                scope=scope or 'main',
                location=location,
                tracking_version=tracking_version,
            ),
        )

    @classmethod
    def decide_ads_for_slot(
        cls,
        *,
        placement_zone: str,
        slot: str = '',
        content_index: int | None = None,
        ad_type: str = '',
        supported_ad_types: list[str] | None = None,
        limit: int = 1,
        state: str = '',
        district: str = '',
        city: str = '',
        village: str = '',
        subdistrict: str = '',
        area_id: str = '',
        scope: str = 'main',
        actor_hash: str = '',
        user=None,
        language: str = '',
        category: str = '',
        device_type: str = '',
        tracking_version: int = 1,
        supports_four_face_3d: bool = False,
    ) -> dict:
        from .models import AdBanner

        ad_types = supported_ad_types
        if ad_type:
            ad_types = [ad_type] if ad_types is None or ad_type in ad_types else []
        ads = cls.get_active_ads(
            placement_zone=placement_zone,
            state=state,
            district=district,
            city=city,
            village=village,
            subdistrict=subdistrict,
            area_id=area_id,
            scope=scope,
            actor_hash=actor_hash,
            user=user,
            language=language,
            category=category,
            device_type=device_type,
            tracking_version=tracking_version,
            ad_types=ad_types,
            supports_four_face_3d=supports_four_face_3d,
        )

        frequency_matched = [
            ad for ad in ads
            if cls._ad_is_due_for_content_index(ad, content_index)
        ]
        selected = frequency_matched[:max(int(limit or 1), 1)]
        if selected:
            reason = 'matched'
        elif ads:
            reason = 'frequency_not_due'
        else:
            reason = 'no_eligible_ads'

        return {
            'should_show': bool(selected),
            'reason': reason,
            'slot': slot or '',
            'placement_zone': placement_zone,
            'content_index': content_index,
            'ads': selected,
            'frequency': {
                'rule': 'show when content_index is divisible by display_frequency; omit content_index for non-feed slots',
                'content_index_required': placement_zone in {
                    AdBanner.PlacementZone.FEED,
                    AdBanner.PlacementZone.SEARCH,
                    AdBanner.PlacementZone.CATEGORY,
                    AdBanner.PlacementZone.UGC_FEED,
                    AdBanner.PlacementZone.VIDEO_FEED,
                },
            },
            'tracking': {
                'impression_endpoint': '/api/v1/ads/event/',
                'click_endpoint': '/api/v1/ads/event/',
                'device_header': 'X-Device-ID',
                'record_impression_when': 'after the ad creative is rendered/viewable, not when this decision API responds',
            },
        }

    @staticmethod
    def _ad_is_due_for_content_index(ad, content_index: int | None) -> bool:
        if content_index is None:
            return True
        frequency = max(int(getattr(ad, 'display_frequency', 1) or 1), 1)
        if frequency <= 1:
            return True
        return content_index > 0 and content_index % frequency == 0

    @staticmethod
    def record_impression(ad_id: str):
        """Fire-and-forget impression counter via Redis."""
        key = AD_IMPRESSION_KEY.format(ad_id=ad_id)
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=None)

    @staticmethod
    def record_click(ad_id: str):
        """Fire-and-forget click counter via Redis."""
        key = AD_CLICK_KEY.format(ad_id=ad_id)
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=None)

    @staticmethod
    def actor_hash(raw_actor: str) -> str:
        actor = (raw_actor or 'unknown').strip() or 'unknown'
        return hashlib.sha256(actor.encode('utf-8')).hexdigest()[:32]

    @classmethod
    def record_event(cls, ad_id: str, event_type: str, actor_hash: str, *, user=None, metadata: dict | None = None, **tracking) -> bool:
        from .tracking import record_event

        recorded = record_event(ad_id, event_type, actor_hash, **tracking)
        if recorded:
            # Analytics is supplementary; the durable ledger is the counting authority.
            transaction.on_commit(lambda: cls.record_analytics_event(
                ad_id, event_type, actor_hash, user=user, metadata=metadata or {},
            ))
        return recorded

    @staticmethod
    def record_analytics_event(ad_id: str, event_type: str, actor_hash: str, *, user=None, metadata: dict | None = None) -> None:
        try:
            from apps.analytics.models import AnalyticsEvent
            from apps.analytics.services import AnalyticsEventService

            event_map = {
                'impression': getattr(AnalyticsEvent.EventType, 'AD_IMPRESSION', 'ad_impression'),
                'viewability': getattr(AnalyticsEvent.EventType, 'AD_VIEWABILITY', 'ad_viewability'),
                'click': getattr(AnalyticsEvent.EventType, 'AD_CLICK', 'ad_click'),
                'dismiss': getattr(AnalyticsEvent.EventType, 'AD_DISMISS', 'ad_dismiss'),
                'skip': getattr(AnalyticsEvent.EventType, 'AD_SKIP', 'ad_skip'),
                'hide': getattr(AnalyticsEvent.EventType, 'AD_HIDE', 'ad_hide'),
            }
            if event_type not in event_map:
                return
            payload = {
                'event_type': event_map.get(event_type, event_map['impression']),
                'guest_id': actor_hash,
                'session_id': actor_hash,
                'metadata': {'ad_id': ad_id, 'ad_event_type': event_type, **(metadata or {})},
            }
            AnalyticsEventService.enqueue_event(data=payload, user=user)
        except Exception:
            logger.exception('Failed enqueueing ad analytics event for %s', ad_id)

    @staticmethod
    def campaign_health() -> dict:
        from .models import AdBanner

        now = timezone.now()
        ads = list(
            AdBanner.objects.select_related('area')
            .filter(is_active=True)
            .order_by('-impression_count', '-click_count', '-created_at')
        )
        live_metrics = AdService.live_metrics_for_ads(ads)
        rows = []
        total_impressions = 0
        total_clicks = 0
        running_ads = 0
        geo = {}
        for ad in ads:
            ad_metrics = live_metrics[str(ad.id)]
            impressions = ad_metrics['impression_count']
            clicks = ad_metrics['click_count']
            total_impressions += impressions
            total_clicks += clicks
            if ad.is_running:
                running_ads += 1
            area = getattr(ad, 'area', None)
            geo_key = getattr(area, 'district', '') or getattr(area, 'state', '') or 'Global'
            geo.setdefault(geo_key, {'name': geo_key, 'impressions': 0, 'clicks': 0})
            geo[geo_key]['impressions'] += impressions
            geo[geo_key]['clicks'] += clicks
            ctr = round((clicks / impressions) * 100, 2) if impressions else 0.0
            rows.append({
                'id': str(ad.id),
                'title': ad.title,
                'placement_zone': ad.placement_zone,
                'ad_type': ad.ad_type,
                'area': getattr(area, 'name', '') or '',
                'is_running': ad.is_running,
                'impressions': impressions,
                'clicks': clicks,
                'ctr': ctr,
            })
        for item in geo.values():
            item['ctr'] = round((item['clicks'] / item['impressions']) * 100, 2) if item['impressions'] else 0.0
        ctr = round((total_clicks / total_impressions) * 100, 2) if total_impressions else 0.0
        from .tracking import delivery_summary
        delivery = delivery_summary()
        return {
            'active_ads': len(ads),
            'running_ads': running_ads,
            'total_impressions': total_impressions,
            'total_clicks': total_clicks,
            'ctr': ctr,
            'fill_rate': delivery['fill_rate'],
            'delivery': delivery,
            'top_campaigns': sorted(rows, key=lambda item: (item['clicks'], item['impressions']), reverse=True)[:10],
            'low_performing_campaigns': [item for item in rows if item['impressions'] >= 100 and item['ctr'] < 0.5][:10],
            'geo_performance': sorted(geo.values(), key=lambda item: item['impressions'], reverse=True)[:20],
            'recommendation_ad_ratio': {'recommendations': None, 'ads': running_ads, 'note': 'Ad ratio is frontend placement-driven in current VARADHI contract.'},
        }

    @staticmethod
    def invalidate_ad_cache(placement_zone: str = None):
        pattern = 'ads:*'
        if placement_zone:
            pattern = f'ads:{placement_zone}:active:*'
        try:
            cache.delete_pattern(pattern)
        except Exception:
            if placement_zone:
                cache.delete(AD_CACHE_KEY.format(placement_zone=placement_zone, location_key='global'))
            else:
                cache.delete(AD_CACHE_KEY.format(placement_zone='feed', location_key='global'))
                cache.delete(AD_CACHE_KEY.format(placement_zone='article_detail', location_key='global'))

    @staticmethod
    @transaction.atomic
    def reset_metrics(ad_id: str):
        from .models import AdBanner

        ad = AdBanner.all_objects.select_for_update().get(id=ad_id)
        ad.impression_count = 0
        ad.click_count = 0
        ad.viewable_impression_count = ad.verified_impression_count = ad.legacy_impression_count = 0
        ad.metrics_reset_at = timezone.now()
        ad.legacy_cache_impressions_imported = int(cache.get(AD_IMPRESSION_KEY.format(ad_id=ad.id)) or 0)
        ad.legacy_cache_clicks_imported = int(cache.get(AD_CLICK_KEY.format(ad_id=ad.id)) or 0)
        ad.save(update_fields=['impression_count', 'click_count', 'viewable_impression_count',
                              'verified_impression_count', 'legacy_impression_count', 'metrics_reset_at',
                              'legacy_cache_impressions_imported', 'legacy_cache_clicks_imported', 'updated_at'])
        return ad

    @staticmethod
    @transaction.atomic
    def sync_metrics_from_cache(ad_id: str) -> dict:
        from .models import AdBanner

        ad = AdBanner.all_objects.select_for_update().get(id=ad_id)
        imp_key = AD_IMPRESSION_KEY.format(ad_id=ad.id)
        clk_key = AD_CLICK_KEY.format(ad_id=ad.id)
        impression_snapshot = int(cache.get(imp_key) or 0)
        click_snapshot = int(cache.get(clk_key) or 0)
        impressions = max(0, impression_snapshot - ad.legacy_cache_impressions_imported)
        clicks = max(0, click_snapshot - ad.legacy_cache_clicks_imported)
        if impressions or clicks:
            AdBanner.all_objects.filter(id=ad.id).update(
                impression_count=F('impression_count') + impressions,
                click_count=F('click_count') + clicks,
                legacy_cache_impressions_imported=max(impression_snapshot, ad.legacy_cache_impressions_imported),
                legacy_cache_clicks_imported=max(click_snapshot, ad.legacy_cache_clicks_imported),
            )
            ad.refresh_from_db()
        return {'ad': ad, 'synced_impressions': impressions, 'synced_clicks': clicks}

    @staticmethod
    def _location_payload(*, state='', district='', city='', village='', subdistrict='', area_id='', scope='main') -> dict:
        return {
            'scope': (scope or 'main').strip().lower(),
            'area_id': str(area_id or '').strip(),
            'state': (state or '').strip(),
            'district': (district or '').strip(),
            'city': (city or '').strip(),
            'village': (village or '').strip(),
            'subdistrict': (subdistrict or '').strip(),
        }

    @staticmethod
    def _location_cache_key(location: dict) -> str:
        parts = [
            location.get('scope') or 'main',
            location.get('area_id') or 'noarea',
            location.get('state') or 'all',
            location.get('district') or 'all',
            location.get('city') or 'all',
            location.get('subdistrict') or 'all',
            location.get('village') or 'all',
        ]
        return ':'.join(str(part).strip().lower().replace(':', '-') for part in parts)

    @staticmethod
    def _target_q(location: dict):
        global_q = models.Q(target_scope='global') | models.Q(target_scope='')
        area_id = location.get('area_id') or ''
        if area_id:
            return global_q | models.Q(target_scope='area', area_id=area_id, area__is_active=True)

        state = location.get('state') or ''
        district = location.get('district') or ''
        city = location.get('city') or ''
        village = location.get('village') or ''
        subdistrict = location.get('subdistrict') or ''
        if not any([state, district, city, village, subdistrict]):
            return global_q

        area_q = models.Q(target_scope='area')
        state_campaign_q = models.Q(pk__isnull=True)
        if state:
            state_campaign_q = models.Q(
                target_scope='area',
                area__state__iexact=state,
                area__district='',
                area__city='',
                area__subdistrict='',
                area__village='',
            )
        if village:
            area_q &= models.Q(area__village__iexact=village)
            if subdistrict:
                area_q &= models.Q(area__subdistrict__iexact=subdistrict)
            if district:
                area_q &= models.Q(area__district__iexact=district)
            if state:
                area_q &= models.Q(area__state__iexact=state)
        elif subdistrict:
            area_q &= models.Q(area__subdistrict__iexact=subdistrict)
            area_q &= models.Q(area__city='', area__village='')
            if district:
                area_q &= models.Q(area__district__iexact=district)
            if state:
                area_q &= models.Q(area__state__iexact=state)
        elif city:
            area_q &= models.Q(area__city__iexact=city)
            area_q &= models.Q(area__subdistrict='', area__village='')
            if district:
                area_q &= models.Q(area__district__iexact=district)
            if state:
                area_q &= models.Q(area__state__iexact=state)
        elif district:
            area_q &= models.Q(area__district__iexact=district)
            area_q &= models.Q(area__city='', area__subdistrict='', area__village='')
            if state:
                area_q &= models.Q(area__state__iexact=state)
        elif state:
            area_q &= models.Q(area__state__iexact=state)
            area_q &= models.Q(area__district='', area__city='', area__subdistrict='', area__village='')

        district_campaign_q = models.Q(pk__isnull=True)
        if district:
            district_campaign_q = models.Q(
                target_scope='area',
                area__district__iexact=district,
                area__city='',
                area__subdistrict='',
                area__village='',
            )
            if state:
                district_campaign_q &= models.Q(area__state__iexact=state)

        subdistrict_campaign_q = models.Q(pk__isnull=True)
        if subdistrict:
            subdistrict_campaign_q = models.Q(
                target_scope='area',
                area__subdistrict__iexact=subdistrict,
                area__city='',
                area__village='',
            )
            if district:
                subdistrict_campaign_q &= models.Q(area__district__iexact=district)
            if state:
                subdistrict_campaign_q &= models.Q(area__state__iexact=state)

        return global_q | (models.Q(area__is_active=True) & (
            state_campaign_q | district_campaign_q | subdistrict_campaign_q | area_q
        ))


# Fix: import models inside method to avoid circular imports
from django.db import models


class AdvertisementBookingService:
    @staticmethod
    def get_pricing(*, ad_type: str, duration_days: int, area=None):
        from .models import AdvertisementPricing

        if duration_days <= 0:
            raise ValidationError('duration_days must be greater than zero.')
        if ad_type == AdvertisementPricing.AdType.LOCAL and not area:
            raise ValidationError('area_id is required for local advertisements.')
        if ad_type == AdvertisementPricing.AdType.MAIN:
            area = None

        filters = {
            'ad_type': ad_type,
            'duration_days': duration_days,
            'is_active': True,
            'area': area,
        }
        return AdvertisementPricing.objects.select_related('area').filter(**filters).first()

    @classmethod
    def create_booking(
        cls,
        *,
        advertiser_name,
        phone,
        business_name,
        ad_type,
        area,
        duration_days,
        message='',
        coverage_scope='global',
        ad_format='banner',
    ):
        from .models import AdvertisementBooking, AdvertisementPricing

        pricing = cls.get_pricing(ad_type=ad_type, duration_days=duration_days, area=area)
        if pricing is None:
            raise AdvertisementPricing.DoesNotExist

        booking = AdvertisementBooking(
            advertiser_name=advertiser_name,
            phone=phone,
            business_name=business_name,
            ad_type=ad_type,
            coverage_scope=coverage_scope,
            ad_format=ad_format,
            area=pricing.area,
            duration_days=duration_days,
            quoted_price=pricing.price,
            currency=pricing.currency,
            message=message or '',
        )
        booking.whatsapp_url = cls.build_whatsapp_url(booking)
        booking.full_clean()
        booking.save()
        return booking

    @staticmethod
    def build_whatsapp_url(booking) -> str:
        raw_phone = getattr(settings, 'ADS_WHATSAPP_PHONE', '') or ''
        target_phone = re.sub(r'\D+', '', raw_phone)
        if not target_phone:
            return ''
        area_name = booking.area.name if booking.area_id else ''
        lines = [
            'VARADHI advertisement inquiry',
            f'Advertiser: {booking.advertiser_name}',
            f'Phone: {booking.phone}',
            f'Business: {booking.business_name}',
            f'Ad type: {booking.ad_type}',
            f'Coverage: {booking.coverage_scope}',
            f'Ad format: {booking.ad_format}',
            f'Duration: {booking.duration_days} days',
            f'Quoted price: {booking.currency} {booking.quoted_price}',
        ]
        if area_name:
            lines.insert(5, f'Area: {area_name}')
        if booking.message:
            lines.append(f'Message: {booking.message}')
        return f'https://wa.me/{target_phone}?text={quote(chr(10).join(lines))}'

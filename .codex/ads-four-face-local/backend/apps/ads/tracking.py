"""Versioned ad offers and transactional event accounting.

Legacy events remain explicitly unverified. An opaque offer proves issuance,
not human attention: device headers and visibility reports remain client input.
"""
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, F, Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from .models import AdBanner, AdCampaign, AdCampaignDailyDelivery, AdDeliveryEvent, AdExposure, AdOpportunity


def creative_revision(ad, variant=None):
    sources = [
        ad.ad_type, ad.image.name, ad.image_url, ad.video_file.name,
        ad.video_url, ad.destination_url, str(ad.campaign_id or ''),
        [str(variant.pk), variant.image_url, variant.video_url, variant.destination_url,
         variant.video_duration_ms] if variant else None,
    ]
    if ad.presentation_mode == 'four_faces':
        sources.append(['four_faces', [(row.face, row.image.name, row.image_url, row.updated_at.isoformat())
                                      for row in ad.faces.order_by('face')]])
    return hashlib.sha256(json.dumps(sources).encode()).hexdigest()


def issue_exposures(ads, actor_hash, *, language='', category='', location=None,
                    placement_zone=None, ad_types=None, supports_four_face_3d=False):
    from .campaigns import capacity, eligible, select_variant
    now = timezone.now()
    language, category = language.strip().lower(), category.strip().lower()
    if location is not None:
        location = {k: str(v or '').strip()[:150] for k, v in location.items()
                    if k in {'state', 'district', 'city', 'subdistrict', 'village', 'area_id'}}
    expires = now + timedelta(seconds=max(60, min(settings.ADS_EXPOSURE_TTL_SECONDS, 86400)))
    result = {}
    for candidate in ads:
        # Consistent ad -> campaign lock order for offer reservations and rendering.
        with transaction.atomic():
            ad = AdBanner.objects.select_for_update().filter(pk=candidate.pk).first()
            if ad is None or not ad.is_running:
                continue
            # Recheck current format and zone under the existing ad row lock:
            # a concurrent edit must not turn a compatible decision into an
            # incompatible exposure or reserve managed capacity for it.
            if placement_zone is not None and ad.placement_zone != placement_zone:
                continue
            if ad_types is not None and ad.ad_type not in ad_types:
                continue
            faces = {}
            if ad.presentation_mode == 'four_faces':
                if not supports_four_face_3d or ad.ad_type != 'three_d' or ad.variants.exists():
                    continue
                faces = {row.face: row.resolved_image_url for row in ad.faces.all()}
                if set(faces) != {'front', 'right', 'back', 'left'} or not all(faces.values()):
                    continue
            if location is not None:
                from .services import AdService
                if not AdBanner.objects.filter(pk=ad.pk).filter(AdService._target_q(location)).exists():
                    continue
            campaign = None
            expiry = min(expires, ad.end_date) if ad.end_date else expires
            if ad.campaign_id:
                campaign = AdCampaign.objects.select_for_update().get(pk=ad.campaign_id)
                if not eligible(campaign, language=language, category=category) or not capacity(campaign):
                    continue
                tomorrow = timezone.localdate() + timedelta(days=1)
                midnight = timezone.make_aware(timezone.datetime.combine(tomorrow, timezone.datetime.min.time()))
                expiry = min(expiry, now + timedelta(seconds=300), campaign.end_date, midnight)
            variant = select_variant(ad, actor_hash) if campaign else None
            if campaign and ad.variants.exists() and variant is None:
                continue
            row = AdExposure.objects.create(ad=ad, campaign=campaign, variant=variant,
                actor_hash=actor_hash, placement_zone=ad.placement_zone,
                creative_revision=creative_revision(ad, variant), expires_at=expiry,
                language=language[:10], category=category[:100], location=location or {},
                video_duration_ms=variant.video_duration_ms if variant else 0)
            result[str(ad.pk)] = {'exposure_id': str(row.pk), 'exposure_expires_at': row.expires_at,
                'tracking_version': 2, 'variant_id': str(variant.pk) if variant else None}
            if variant:
                result[str(ad.pk)]['creative'] = {'image_url': variant.image_url or None,
                    'video_url': variant.video_url or None, 'destination_url': variant.destination_url}
            elif faces:
                result[str(ad.pk)]['creative'] = {'image_url': ad.resolved_image_url or None,
                    'video_url': ad.resolved_video_url or None, 'destination_url': ad.destination_url,
                    'presentation_mode': 'four_faces', 'faces': faces}
    return result


@transaction.atomic
def record_event(ad_id, event_type, actor_hash, *, exposure_id=None, placement_zone='',
                 visible_fraction=None, visible_duration_ms=None, video_duration_ms=None,
                 position_ms=None, watch_time_ms=None):
    # Serialize per campaign so legacy dedupe and counters cannot race.
    try:
        ad = AdBanner.objects.select_for_update().get(pk=ad_id)
    except AdBanner.DoesNotExist:
        raise NotFound('Ad not found.')
    now = timezone.now()
    campaign = None
    if ad.campaign_id:
        campaign = AdCampaign.objects.select_for_update().get(pk=ad.campaign_id)
        if not exposure_id:
            raise ValidationError({'exposure_id': 'Managed campaigns require tracking v2.'})
    if not ad.is_running:
        raise ValidationError({'ad_id': 'Ad is not currently running.'})
    if ad.presentation_mode == 'four_faces' and not exposure_id:
        raise ValidationError({'exposure_id': 'Four-face creatives require tracking v2.'})
    if placement_zone and placement_zone != ad.placement_zone:
        raise ValidationError({'placement_zone': 'Placement does not match the campaign.'})
    exposure = None
    if exposure_id:
        exposure = AdExposure.objects.select_for_update().filter(pk=exposure_id, ad=ad).first()
        if exposure is None or exposure.actor_hash != actor_hash:
            raise ValidationError({'exposure_id': 'Exposure is invalid for this device and campaign.'})
        if exposure.expires_at <= now or exposure.placement_zone != ad.placement_zone:
            raise ValidationError({'exposure_id': 'Exposure expired or placement changed. Request a new ad.'})
        if exposure.campaign_id != ad.campaign_id:
            raise ValidationError({'exposure_id': 'Campaign changed. Request a new ad.'})
        if campaign:
            from .campaigns import eligible
            if not eligible(campaign, language=exposure.language, category=exposure.category):
                raise ValidationError({'exposure_id': 'Campaign is not eligible for delivery.'})
        if exposure.variant_id and exposure.variant.status != 'approved':
            raise ValidationError({'exposure_id': 'Creative is no longer approved.'})
        if exposure.creative_revision != creative_revision(ad, exposure.variant):
            raise ValidationError({'exposure_id': 'Creative changed. Request a new ad.'})
        if AdDeliveryEvent.objects.filter(exposure=exposure, event_type=event_type).exists():
            return False
        if event_type == 'viewability':
            minimum = 2000 if ad.ad_type == 'video' else 1000
            if visible_fraction is None or visible_fraction < 0.5 or (visible_duration_ms or 0) < minimum:
                raise ValidationError({'viewability': f'Requires at least 50% visibility for {minimum} ms.'})
        if event_type == 'click' and exposure.rendered_at is None:
            raise ValidationError({'exposure_id': 'Record the rendered impression before a click.'})
        if event_type.startswith('video_'):
            validate_video(exposure, ad, event_type, video_duration_ms, position_ms, watch_time_ms)
    else:
        if event_type.startswith('video_'):
            raise ValidationError({'exposure_id': 'Video telemetry requires tracking v2.'})
        cutoff = now - timedelta(seconds=600 if event_type in {'impression', 'viewability'} else 60)
        if AdDeliveryEvent.objects.filter(ad=ad, actor_hash=actor_hash, event_type=event_type,
                                           created_at__gte=cutoff, exposure__isnull=True).exists():
            return False

    rendered = event_type in {'impression', 'viewability'}
    if exposure:
        count_impression = rendered and exposure.rendered_at is None
        if count_impression:
            exposure.rendered_at = now
        if event_type == 'viewability':
            exposure.viewable_at = now
        exposure.save(update_fields=['rendered_at', 'viewable_at', 'watch_time_ms', 'video_duration_ms'])
    else:
        count_impression = rendered and not AdDeliveryEvent.objects.filter(
            ad=ad, actor_hash=actor_hash, exposure__isnull=True, counts_impression=True,
            created_at__gte=now - timedelta(minutes=10),
        ).exists()
    AdDeliveryEvent.objects.create(ad=ad, exposure=exposure, actor_hash=actor_hash,
                                   event_type=event_type, counts_impression=count_impression,
                                   watch_time_ms=watch_time_ms or 0)
    if count_impression and campaign:
        AdCampaign.objects.filter(pk=campaign.pk).update(delivered_impressions=F('delivered_impressions') + 1)
        daily, _ = AdCampaignDailyDelivery.objects.get_or_create(campaign=campaign, date=timezone.localdate())
        AdCampaignDailyDelivery.objects.filter(pk=daily.pk).update(impressions=F('impressions') + 1)
    updates = {}
    if count_impression:
        updates['impression_count'] = F('impression_count') + 1
        field = 'verified_impression_count' if exposure else 'legacy_impression_count'
        updates[field] = F(field) + 1
    if event_type == 'viewability' and exposure:
        updates['viewable_impression_count'] = F('viewable_impression_count') + 1
    elif event_type == 'click':
        updates['click_count'] = F('click_count') + 1
    if updates:
        AdBanner.objects.filter(pk=ad.pk).update(**updates)
    return True


def slot_opportunity(zone, selected, reason, *, actor_hash='', language='', category='', location=None):
    if reason != 'frequency_not_due':
        AdOpportunity.objects.create(placement_zone=zone, filled=bool(selected), actor_hash=actor_hash,
            language=language.strip().lower()[:10], category=category.strip().lower()[:100], location=location or {})


def validate_video(exposure, ad, event_type, duration, position, watched):
    if ad.ad_type != 'video':
        raise ValidationError({'event_type': 'Video telemetry requires a video ad.'})
    if event_type == 'video_error':
        return
    if not exposure.rendered_at:
        raise ValidationError({'exposure_id': 'Record a rendered impression first.'})
    if not duration or duration > 86400000 or position is None or watched is None:
        raise ValidationError({'video_duration_ms': 'Duration, position_ms and watch_time_ms are required.'})
    if exposure.video_duration_ms and exposure.video_duration_ms != duration:
        raise ValidationError({'video_duration_ms': 'Duration changed for this exposure.'})
    if position > duration or watched > duration or watched < exposure.watch_time_ms:
        raise ValidationError({'watch_time_ms': 'Watch time must be monotonic and within video duration.'})
    fraction = {'video_25': .25, 'video_50': .5, 'video_75': .75, 'video_complete': .9}.get(event_type, 0)
    if position < duration * fraction or watched < duration * fraction:
        raise ValidationError({'position_ms': 'Milestone requires sufficient playback position and watch time.'})
    exposure.video_duration_ms = duration
    exposure.watch_time_ms = watched


def delivery_summary():
    since = timezone.now() - timedelta(days=1)
    opportunities = AdOpportunity.objects.filter(created_at__gte=since).aggregate(
        opportunities=Count('id'), filled=Count('id', filter=Q(filled=True)),
    )
    events = AdDeliveryEvent.objects.filter(created_at__gte=since)
    return {
        **opportunities,
        'fill_rate': round(opportunities['filled'] * 100 / opportunities['opportunities'], 2)
        if opportunities['opportunities'] else None,
        'unique_reach': events.filter(counts_impression=True).values('actor_hash').distinct().count(),
        'rendered_impressions': events.filter(counts_impression=True).count(),
        'viewable_impressions': events.filter(event_type='viewability', exposure__isnull=False).count(),
        'offered_exposures': AdExposure.objects.filter(created_at__gte=since).count(),
        'measurement_scope': 'last_24h; slot fill covers tracking_version=2 decision requests only',
    }

"""Opt-in commercial campaigns; manual payment records are not provider verification."""
import hashlib
import math
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from .models import AdCampaignDailyDelivery, AdConversion, AdExposure, AdPayment


def recorded_payments(campaign):
    return AdPayment.objects.filter(invoice__campaign=campaign, invoice__currency=campaign.currency, invoice__status='issued',
                                    status='recorded').aggregate(total=Sum('amount'))['total'] or Decimal('0')


def operational(campaign):
    now = timezone.now()
    if campaign.status != 'active' or not campaign.approved_at:
        return False
    if not campaign.advertiser.is_active or not campaign.start_date or not campaign.end_date:
        return False
    if not campaign.start_date <= now < campaign.end_date:
        return False
    if campaign.booking_id and campaign.booking.status != 'approved':
        return False
    if campaign.require_payment and recorded_payments(campaign) < campaign.contracted_amount:
        return False
    return True


def eligible(campaign, *, language='', category='', version=2):
    if version != 2 or not operational(campaign):
        return False
    language, category = language.strip().lower(), category.strip().lower()
    if campaign.languages and language not in campaign.languages:
        return False
    if campaign.categories and category not in campaign.categories:
        return False
    if campaign.excluded_categories and (not category or category in campaign.excluded_categories):
        return False
    return True


def capacity(campaign):
    """Called under the campaign row lock when reserving an offer."""
    now = timezone.now()
    pending = AdExposure.objects.filter(campaign=campaign, rendered_at__isnull=True, expires_at__gt=now)
    if campaign.impression_goal:
        ceiling = campaign.impression_goal
        if campaign.pacing == 'even':
            fraction = (now - campaign.start_date).total_seconds() / (campaign.end_date - campaign.start_date).total_seconds()
            ceiling = max(1, math.ceil(ceiling * min(1, max(0, fraction))))
        if campaign.delivered_impressions + pending.count() >= ceiling:
            return False
    if campaign.daily_impression_goal:
        delivered = AdCampaignDailyDelivery.objects.filter(campaign=campaign, date=timezone.localdate()).first()
        if (delivered.impressions if delivered else 0) + pending.count() >= campaign.daily_impression_goal:
            return False
    return True


def select_variant(ad, actor_hash):
    field = 'video_url' if ad.ad_type == 'video' else 'image_url'
    variants = list(ad.variants.filter(status='approved').exclude(**{field: ''}).order_by('pk'))
    if not variants:
        return None
    bucket = int(hashlib.sha256(f'{ad.pk}:{actor_hash}'.encode()).hexdigest(), 16) % sum(v.weight for v in variants)
    for variant in variants:
        bucket -= variant.weight
        if bucket < 0:
            return variant


def campaign_report(campaign, days=7):
    since = timezone.now() - timedelta(days=days)
    offers = campaign.exposures.filter(created_at__gte=since)
    events = campaign.exposures.filter(addeliveryevent__event_type='click', addeliveryevent__created_at__gte=since).distinct()
    rendered = campaign.exposures.filter(rendered_at__gte=since)
    conversions = AdConversion.objects.filter(exposure__campaign=campaign, created_at__gte=since)
    variants = list(offers.values('variant_id').annotate(offers=Count('pk', distinct=True),
        rendered=Count('pk', distinct=True, filter=Q(rendered_at__isnull=False)),
        clicks=Count('addeliveryevent', filter=Q(addeliveryevent__event_type='click'))))
    for variant in variants:
        variant['ctr'] = round(variant['clicks'] * 100 / variant['rendered'], 2) if variant['rendered'] else 0
    expected = 0
    if campaign.start_date and campaign.end_date and campaign.end_date > campaign.start_date:
        fraction = (timezone.now() - campaign.start_date).total_seconds() / (campaign.end_date - campaign.start_date).total_seconds()
        expected = math.floor(campaign.impression_goal * min(1, max(0, fraction)))
    return {
        'days': days, 'offered': offers.count(), 'rendered': rendered.count(), 'clicks': events.count(),
        'unique_reach': rendered.values('actor_hash').distinct().count(),
        'delivered_lifetime': campaign.delivered_impressions, 'expected_to_date': expected,
        'underdelivery': campaign.delivered_impressions < expected * .8,
        'contracted_amount': str(campaign.contracted_amount), 'currency': campaign.currency,
        'invoiced_amount': str(campaign.invoices.filter(status='issued').aggregate(n=Sum('amount'))['n'] or 0),
        'manually_recorded_payments': str(recorded_payments(campaign)), 'provider_verified': False,
        'finance_scope': 'Lifetime commercial records; conversion values use the requested event-time window.',
        'by_day': list(rendered.annotate(day=TruncDate('rendered_at')).values('day').annotate(impressions=Count('pk')).order_by('day')),
        'by_zone': list(rendered.values('placement_zone').annotate(impressions=Count('pk'))),
        'by_location': list(rendered.values('location').annotate(impressions=Count('pk')).order_by('-impressions')[:500]),
        'location_groups_limit': 500,
        'by_variant': variants,
        'video_events': list(offers.filter(addeliveryevent__event_type__startswith='video_')
                             .values('addeliveryevent__event_type').annotate(count=Count('addeliveryevent'))),
        'watch_time_ms': offers.aggregate(n=Sum('watch_time_ms'))['n'] or 0,
        'advertiser_reported_conversion_value': str(conversions.aggregate(n=Sum('value'))['n'] or 0),
        'conversions': conversions.count(),
        'cohort_scope': 'Variant, video and watch-time breakdowns cover offers created in the requested window.',
        'experiment_note': 'Descriptive results only; no automatic winner selection or significance claim.',
    }

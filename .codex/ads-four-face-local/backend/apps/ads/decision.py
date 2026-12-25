from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Iterable

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.core.utils.logging import structured_log


AD_DECISION_CACHE_TTL = 30
AD_FREQUENCY_HOUR_KEY = 'ads:freq:hour:{ad_id}:{actor_hash}'
AD_FREQUENCY_DAY_KEY = 'ads:freq:day:{ad_id}:{actor_hash}'
AD_CAMPAIGN_DAY_KEY = 'ads:campaign:day:{ad_id}'

DEFAULT_AD_DECISION_WEIGHTS = {
    'location_relevance': 4.0,
    'interest_relevance': 2.0,
    'language_relevance': 1.0,
    'historical_ctr': 2.5,
    'campaign_priority': 1.0,
    'freshness': 0.5,
    'pacing': 1.5,
    'frequency_penalty': 3.0,
}


def _seconds_until_local_midnight() -> int:
    now = timezone.localtime()
    tomorrow = now.date() + timedelta(days=1)
    midnight = timezone.make_aware(timezone.datetime.combine(tomorrow, timezone.datetime.min.time()), now.tzinfo)
    return max(int((midnight - now).total_seconds()), 60)


@dataclass(frozen=True)
class AdDecisionContext:
    placement_zone: str
    actor_hash: str = ''
    user: object | None = None
    language: str = ''
    category: str = ''
    device_type: str = ''
    scope: str = 'main'
    location: dict = field(default_factory=dict)
    tracking_version: int = 1


@dataclass(frozen=True)
class AdDecision:
    ad: object
    score: float
    breakdown: dict


class AdDecisionEngine:
    """Scores existing AdBanner inventory without changing public ad contracts."""

    @classmethod
    def decide(cls, ads: Iterable, *, context: AdDecisionContext, explain: bool = False) -> list[AdDecision]:
        started = time.monotonic()
        ads = cls._dedupe(list(ads))
        if not ads:
            return []
        weights = cls._weights()
        profile = cls._interest_profile(context.user)
        signal_context = cls._bulk_signal_context(ads, context)
        decisions = []
        for ad in ads:
            if ad.campaign_id:
                from .campaigns import eligible
                if not eligible(ad.campaign, language=context.language, category=context.category,
                                version=context.tracking_version):
                    continue
            if cls._frequency_blocked(ad, context, signal_context):
                continue
            score, breakdown = cls._score(ad, context=context, profile=profile, weights=weights, signal_context=signal_context)
            if ad.campaign_id:
                score += ad.campaign.priority
            decisions.append(AdDecision(ad=ad, score=score, breakdown=breakdown if explain else {}))
        ranked = sorted(decisions, key=lambda item: (item.score, getattr(item.ad, 'created_at', None) or timezone.datetime.min.replace(tzinfo=timezone.utc), str(item.ad.id)), reverse=True)
        structured_log(
            'info',
            'ad_decision_complete',
            placement_zone=context.placement_zone,
            candidates=len(ads),
            returned=len(ranked),
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        return ranked

    @classmethod
    def selected_ads(cls, ads: Iterable, *, context: AdDecisionContext) -> list:
        return [item.ad for item in cls.decide(ads, context=context)]

    @classmethod
    def record_served(cls, ad_id: str, actor_hash: str) -> None:
        if not actor_hash:
            return
        day_ttl = _seconds_until_local_midnight()
        for key, ttl in (
            (AD_FREQUENCY_HOUR_KEY.format(ad_id=ad_id, actor_hash=actor_hash), 3600),
            (AD_FREQUENCY_DAY_KEY.format(ad_id=ad_id, actor_hash=actor_hash), day_ttl),
            (AD_CAMPAIGN_DAY_KEY.format(ad_id=ad_id), day_ttl),
        ):
            try:
                cache.incr(key)
            except ValueError:
                cache.set(key, 1, timeout=ttl)

    @staticmethod
    def _dedupe(ads: list) -> list:
        seen = set()
        unique = []
        for ad in ads:
            if ad.id in seen:
                continue
            seen.add(ad.id)
            unique.append(ad)
        return unique

    @staticmethod
    def _weights() -> dict:
        return {**DEFAULT_AD_DECISION_WEIGHTS, **(getattr(settings, 'AD_DECISION_WEIGHTS', {}) or {})}

    @staticmethod
    def _interest_profile(user):
        if not user or not getattr(user, 'is_authenticated', False):
            return None
        try:
            from apps.analytics.personalization import InterestProfileService
            return InterestProfileService.profile_for_user(user)
        except Exception:
            return None

    @classmethod
    def _frequency_blocked(cls, ad, context: AdDecisionContext, signal_context: dict | None = None) -> bool:
        if not context.actor_hash:
            return False
        hourly_cap = int(getattr(settings, 'ADS_FREQUENCY_HOURLY_CAP', 4) or 0)
        daily_cap = int(getattr(ad, 'daily_max_impressions_per_user', 0) or 0)
        if daily_cap <= 0:
            daily_cap = int(getattr(settings, 'ADS_FREQUENCY_DAILY_CAP', 20) or 0)
        campaign_daily_cap = int(getattr(settings, 'ADS_CAMPAIGN_DAILY_IMPRESSION_CAP', 0) or 0)
        checks = []
        if hourly_cap > 0:
            checks.append((AD_FREQUENCY_HOUR_KEY.format(ad_id=ad.id, actor_hash=context.actor_hash), hourly_cap))
        if daily_cap > 0:
            checks.append((AD_FREQUENCY_DAY_KEY.format(ad_id=ad.id, actor_hash=context.actor_hash), daily_cap))
        if campaign_daily_cap > 0:
            checks.append((AD_CAMPAIGN_DAY_KEY.format(ad_id=ad.id), campaign_daily_cap))
        cached_counts = (signal_context or {}).get('frequency_counts', {})
        for key, cap in checks:
            try:
                value = cached_counts[key] if key in cached_counts else cache.get(key)
                if int(value or 0) >= cap:
                    structured_log(
                        'info',
                        'ad_frequency_blocked',
                        ad_id=str(getattr(ad, 'id', '')),
                        placement_zone=context.placement_zone,
                        cap=cap,
                        count=int(value or 0),
                    )
                    return True
            except Exception:
                continue
        return False

    @staticmethod
    def _bulk_signal_context(ads: list, context: AdDecisionContext) -> dict:
        metric_keys = []
        frequency_keys = []
        for ad in ads:
            metric_keys.extend([f'ad:{ad.id}:impressions', f'ad:{ad.id}:clicks'])
            if context.actor_hash:
                frequency_keys.extend([
                    AD_FREQUENCY_HOUR_KEY.format(ad_id=ad.id, actor_hash=context.actor_hash),
                    AD_FREQUENCY_DAY_KEY.format(ad_id=ad.id, actor_hash=context.actor_hash),
                    AD_CAMPAIGN_DAY_KEY.format(ad_id=ad.id),
                ])
        try:
            metric_counts = cache.get_many(metric_keys) if metric_keys else {}
            for ad in ads:
                for suffix, imported in [('impressions', ad.legacy_cache_impressions_imported),
                                         ('clicks', ad.legacy_cache_clicks_imported)]:
                    key = f'ad:{ad.id}:{suffix}'
                    metric_counts[key] = max(0, int(metric_counts.get(key) or 0) - imported)
        except Exception:
            metric_counts = {}
        try:
            frequency_counts = cache.get_many(frequency_keys) if frequency_keys else {}
        except Exception:
            frequency_counts = {}
        if context.actor_hash:
            from .models import AdDeliveryEvent
            from django.db.models import Count, Q

            now = timezone.now()
            midnight = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
            since = min(midnight, now - timedelta(hours=1))
            rows = AdDeliveryEvent.objects.filter(
                ad_id__in=[ad.pk for ad in ads], counts_impression=True, created_at__gte=since,
            ).values('ad_id').annotate(
                hour=Count('id', filter=Q(actor_hash=context.actor_hash, created_at__gte=now - timedelta(hours=1))),
                day=Count('id', filter=Q(actor_hash=context.actor_hash, created_at__gte=midnight)),
                campaign=Count('id', filter=Q(created_at__gte=midnight)),
            )
            for row in rows:
                for key, value in [
                    (AD_FREQUENCY_HOUR_KEY.format(ad_id=row['ad_id'], actor_hash=context.actor_hash), row['hour']),
                    (AD_FREQUENCY_DAY_KEY.format(ad_id=row['ad_id'], actor_hash=context.actor_hash), row['day']),
                    (AD_CAMPAIGN_DAY_KEY.format(ad_id=row['ad_id']), row['campaign']),
                ]:
                    frequency_counts[key] = int(frequency_counts.get(key) or 0) + value
        return {'metric_counts': metric_counts, 'frequency_counts': frequency_counts}

    @classmethod
    def _score(cls, ad, *, context: AdDecisionContext, profile, weights: dict, signal_context: dict | None = None) -> tuple[float, dict]:
        breakdown = {
            'location_relevance': cls._location_relevance(ad, context.location),
            'interest_relevance': cls._interest_relevance(ad, context.category, profile),
            'language_relevance': cls._language_relevance(ad, context.language),
            'historical_ctr': cls._historical_ctr(ad, signal_context),
            'campaign_priority': cls._campaign_priority(ad),
            'freshness': cls._freshness(ad),
            'pacing': cls._pacing(ad, signal_context),
            'frequency_penalty': cls._frequency_penalty(ad, context, signal_context),
        }
        score = 0.0
        for key, value in breakdown.items():
            if key == 'frequency_penalty':
                score -= float(weights.get(key, 0.0)) * value
            else:
                score += float(weights.get(key, 0.0)) * value
        return round(score, 4), {key: round(value, 4) for key, value in breakdown.items()}

    @staticmethod
    def _location_relevance(ad, location: dict) -> float:
        if getattr(ad, 'target_scope', '') == 'global' or not getattr(ad, 'area', None):
            return 0.25
        area = ad.area
        checks = [
            ('village', 1.0),
            ('subdistrict', 0.85),
            ('city', 0.75),
            ('district', 0.65),
            ('state', 0.45),
        ]
        for field, score in checks:
            wanted = (location or {}).get(field) or ''
            actual = getattr(area, field, '') or ''
            if wanted and actual and wanted.strip().lower() == actual.strip().lower():
                return score
        return 0.0

    @staticmethod
    def _interest_relevance(ad, category: str, profile) -> float:
        haystack = f'{getattr(ad, "title", "")} {getattr(ad, "ad_type", "")} {getattr(getattr(ad, "area", None), "name", "")}'.lower()
        if category and category.lower() in haystack:
            return 0.5
        if not profile:
            return 0.0
        top_weight = max((profile.category_weights or {}).values() or [0.0])
        return min(float(top_weight) / 10.0, 1.0)

    @staticmethod
    def _language_relevance(ad, language: str) -> float:
        if not language:
            return 0.0
        text = f'{getattr(ad, "title", "")} {getattr(getattr(ad, "area", None), "name", "")}'.lower()
        if language.lower() in text:
            return 0.5
        return 0.1

    @staticmethod
    def _historical_ctr(ad, signal_context: dict | None = None) -> float:
        impressions = int(getattr(ad, 'impression_count', 0) or 0)
        clicks = int(getattr(ad, 'click_count', 0) or 0)
        try:
            metric_counts = (signal_context or {}).get('metric_counts', {})
            imp_key = f'ad:{ad.id}:impressions'
            clk_key = f'ad:{ad.id}:clicks'
            impressions += int(metric_counts[imp_key] if imp_key in metric_counts else cache.get(imp_key) or 0)
            clicks += int(metric_counts[clk_key] if clk_key in metric_counts else cache.get(clk_key) or 0)
        except Exception:
            pass
        return min(float(clicks) / float(impressions), 1.0) if impressions else 0.0

    @staticmethod
    def _campaign_priority(ad) -> float:
        frequency = max(int(getattr(ad, 'display_frequency', 5) or 5), 1)
        return min(1.0 / frequency, 1.0)

    @staticmethod
    def _freshness(ad) -> float:
        created_at = getattr(ad, 'created_at', None)
        if not created_at:
            return 0.0
        age_days = max((timezone.now() - created_at).total_seconds() / 86400.0, 0.0)
        return 1.0 / (1.0 + age_days / 7.0)

    @staticmethod
    def _pacing(ad, signal_context: dict | None = None) -> float:
        start = getattr(ad, 'start_date', None) or getattr(ad, 'created_at', None)
        end = getattr(ad, 'end_date', None)
        if not start or not end or end <= start:
            return 0.5
        now = timezone.now()
        total = max((end - start).total_seconds(), 1.0)
        elapsed_ratio = min(max((now - start).total_seconds() / total, 0.0), 1.0)
        impressions = int(getattr(ad, 'impression_count', 0) or 0)
        try:
            metric_counts = (signal_context or {}).get('metric_counts', {})
            imp_key = f'ad:{ad.id}:impressions'
            impressions += int(metric_counts[imp_key] if imp_key in metric_counts else cache.get(imp_key) or 0)
        except Exception:
            pass
        expected = max(elapsed_ratio * max(impressions, 1), 1.0)
        if impressions <= expected:
            return 1.0
        return max(0.0, 1.0 - math.log1p(impressions - expected) / 10.0)

    @staticmethod
    def _frequency_penalty(ad, context: AdDecisionContext, signal_context: dict | None = None) -> float:
        if not context.actor_hash:
            return 0.0
        try:
            frequency_counts = (signal_context or {}).get('frequency_counts', {})
            hour_key = AD_FREQUENCY_HOUR_KEY.format(ad_id=ad.id, actor_hash=context.actor_hash)
            day_key = AD_FREQUENCY_DAY_KEY.format(ad_id=ad.id, actor_hash=context.actor_hash)
            hourly = int(frequency_counts[hour_key] if hour_key in frequency_counts else cache.get(hour_key) or 0)
            daily = int(frequency_counts[day_key] if day_key in frequency_counts else cache.get(day_key) or 0)
        except Exception:
            return 0.0
        return min((hourly * 0.25) + (daily * 0.05), 1.0)


def decision_cache_key(context: AdDecisionContext, location_key: str) -> str:
    parts = [
        context.placement_zone,
        location_key,
        context.language or 'all',
        context.category or 'all',
        context.device_type or 'all',
        context.actor_hash or 'anonymous',
    ]
    return 'ads:decision:' + ':'.join(str(part).strip().lower().replace(':', '-') for part in parts)

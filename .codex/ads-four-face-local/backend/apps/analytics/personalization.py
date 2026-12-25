from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.analytics.models import AnalyticsEvent, UserInterestProfile
from apps.core.utils.logging import structured_log


DEFAULT_AI_RANKING_WEIGHTS = {
    'enabled': True,
    'ai_weight': 1.0,
    'category_affinity': 3.0,
    'location_affinity': 2.5,
    'language_match': 1.0,
    'freshness': 2.0,
    'trending': 1.5,
    'editorial_priority': 1.0,
    'breaking_boost': 2.0,
    'featured_boost': 1.2,
    'notification_engagement': 1.0,
    'search_engagement': 0.8,
    'historical_ctr': 2.0,
}
PROFILE_CACHE_TTL = 300
MAX_VECTOR_SIZE = 50


@dataclass(frozen=True)
class ArticleScore:
    article: object
    score: float
    breakdown: dict


class InterestProfileService:
    EVENT_DELTAS = {
        AnalyticsEvent.EventType.ARTICLE_IMPRESSION: 0.03,
        AnalyticsEvent.EventType.ARTICLE_OPEN: 0.25,
        AnalyticsEvent.EventType.SCROLL_DEPTH: 0.15,
        AnalyticsEvent.EventType.READ_COMPLETION: 0.55,
        AnalyticsEvent.EventType.BOOKMARK: 0.75,
        AnalyticsEvent.EventType.SHARE: 0.85,
        AnalyticsEvent.EventType.REACTION: 0.35,
        AnalyticsEvent.EventType.NOTIFICATION_OPENED: 0.4,
        AnalyticsEvent.EventType.SEARCH_QUERY: 0.2,
        AnalyticsEvent.EventType.RECOMMENDATION_CLICK: 0.35,
        AnalyticsEvent.EventType.RECOMMENDATION_DWELL: 0.25,
    }

    @classmethod
    @transaction.atomic
    def update_from_event(cls, event: AnalyticsEvent) -> UserInterestProfile | None:
        if not event.user_id and not event.guest_hash:
            return None
        lookup = {'user': event.user} if event.user_id else {'guest_hash': event.guest_hash}
        profile, _created = UserInterestProfile.objects.select_for_update().get_or_create(**lookup)
        cls._apply_event(profile, event)
        profile.save(update_fields=[
            'category_weights', 'location_weights', 'language_weights', 'time_of_day_weights',
            'search_terms', 'notification_weights', 'total_events', 'last_event_at', 'updated_at',
        ])
        cls.invalidate_cache(profile)
        return profile

    @classmethod
    def _apply_event(cls, profile: UserInterestProfile, event: AnalyticsEvent) -> None:
        delta = cls._event_delta(event)
        if event.category_id:
            cls._bump(profile.category_weights, str(event.category_id), delta)
        for key in cls._location_keys(event):
            cls._bump(profile.location_weights, key, delta)
        if event.language:
            cls._bump(profile.language_weights, event.language, min(delta, 0.25))
        cls._bump(profile.time_of_day_weights, str(event.occurred_at.hour), min(delta, 0.2))
        if event.event_type == AnalyticsEvent.EventType.NOTIFICATION_OPENED and event.notification_id:
            cls._bump(profile.notification_weights, str(event.notification_id), delta)
        query = (event.metadata or {}).get('query') or (event.metadata or {}).get('keyword')
        if query:
            cls._bump(profile.search_terms, str(query).strip().lower()[:80], min(delta, 0.25))
        profile.category_weights = cls._trim(profile.category_weights)
        profile.location_weights = cls._trim(profile.location_weights)
        profile.language_weights = cls._trim(profile.language_weights)
        profile.time_of_day_weights = cls._trim(profile.time_of_day_weights, limit=24)
        profile.search_terms = cls._trim(profile.search_terms)
        profile.notification_weights = cls._trim(profile.notification_weights)
        profile.total_events += 1
        profile.last_event_at = event.occurred_at

    @classmethod
    def rebuild_profiles(cls, *, since=None, limit: int | None = None) -> int:
        qs = AnalyticsEvent.objects.filter(Q(user__isnull=False) | ~Q(guest_hash=''))
        if since:
            qs = qs.filter(occurred_at__gte=since)

        if limit:
            event_ids = list(qs.order_by('-occurred_at').values_list('pk', flat=True)[:limit])
            qs = AnalyticsEvent.objects.filter(pk__in=event_ids)

        qs = qs.order_by('occurred_at', 'pk')
        rebuilt = {}
        processed = 0
        for event in qs.iterator(chunk_size=500):
            if event.user_id:
                key = ('user', event.user_id)
                profile = rebuilt.setdefault(key, UserInterestProfile(user_id=event.user_id))
            else:
                key = ('guest', event.guest_hash)
                profile = rebuilt.setdefault(key, UserInterestProfile(guest_hash=event.guest_hash))
            cls._apply_event(profile, event)
            processed += 1

        if not rebuilt:
            structured_log('info', 'interest_profiles_rebuilt', processed=0, profiles=0)
            return 0

        user_ids = [value for kind, value in rebuilt if kind == 'user']
        guest_hashes = [value for kind, value in rebuilt if kind == 'guest']
        identity_filter = Q(user_id__in=user_ids) | Q(guest_hash__in=guest_hashes)
        now = timezone.now()

        with transaction.atomic():
            existing = {
                ('user', profile.user_id) if profile.user_id else ('guest', profile.guest_hash): profile
                for profile in UserInterestProfile.objects.select_for_update().filter(identity_filter)
            }
            to_create = []
            to_update = []
            for key, calculated in rebuilt.items():
                profile = existing.get(key)
                if profile is None:
                    calculated.updated_at = now
                    to_create.append(calculated)
                    continue
                profile.category_weights = calculated.category_weights
                profile.location_weights = calculated.location_weights
                profile.language_weights = calculated.language_weights
                profile.time_of_day_weights = calculated.time_of_day_weights
                profile.search_terms = calculated.search_terms
                profile.notification_weights = calculated.notification_weights
                profile.total_events = calculated.total_events
                profile.last_event_at = calculated.last_event_at
                profile.updated_at = now
                to_update.append(profile)

            if to_create:
                UserInterestProfile.objects.bulk_create(to_create, batch_size=500)
            if to_update:
                UserInterestProfile.objects.bulk_update(
                    to_update,
                    [
                        'category_weights', 'location_weights', 'language_weights',
                        'time_of_day_weights', 'search_terms', 'notification_weights',
                        'total_events', 'last_event_at', 'updated_at',
                    ],
                    batch_size=500,
                )

        cache.delete_many([f'ai_profile:{kind}:{value}' for kind, value in rebuilt])
        structured_log('info', 'interest_profiles_rebuilt', processed=processed, profiles=len(rebuilt))
        return processed

    @staticmethod
    def profile_for_user(user):
        if not user or not getattr(user, 'is_authenticated', False):
            return None
        key = f'ai_profile:user:{user.id}'
        cached = cache.get(key)
        if cached is not None:
            return cached
        profile = UserInterestProfile.objects.filter(user=user).first()
        cache.set(key, profile, PROFILE_CACHE_TTL)
        return profile

    @staticmethod
    def invalidate_cache(profile: UserInterestProfile) -> None:
        if profile.user_id:
            cache.delete(f'ai_profile:user:{profile.user_id}')
        if profile.guest_hash:
            cache.delete(f'ai_profile:guest:{profile.guest_hash}')

    @classmethod
    def _event_delta(cls, event: AnalyticsEvent) -> float:
        base = cls.EVENT_DELTAS.get(event.event_type, 0.05)
        if event.dwell_seconds:
            base += min(event.dwell_seconds / 300.0, 0.5)
        if event.scroll_depth:
            base += min(event.scroll_depth / 100.0, 1.0) * 0.2
        return round(min(base, 1.0), 4)

    @staticmethod
    def _location_keys(event: AnalyticsEvent) -> list[str]:
        keys = []
        for level in ('state', 'district', 'subdistrict', 'village'):
            value = getattr(event, f'{level}_id', None)
            if value:
                keys.append(f'{level}:{value}')
        return keys

    @staticmethod
    def _bump(weights: dict, key: str, delta: float) -> None:
        if not key:
            return
        weights[key] = round(min(float(weights.get(key, 0.0)) + float(delta), 10.0), 4)

    @staticmethod
    def _trim(weights: dict, *, limit: int = MAX_VECTOR_SIZE) -> dict:
        return dict(sorted((weights or {}).items(), key=lambda item: item[1], reverse=True)[:limit])


class AIPersonalizationRankingService:
    @classmethod
    def weights(cls, variant: str | None = None) -> dict:
        configured = getattr(settings, 'AI_RANKING_WEIGHTS', None) or DEFAULT_AI_RANKING_WEIGHTS
        try:
            if variant:
                cached = cache.get(f'ai_ranking_weights:{variant}')
                if cached:
                    return {**DEFAULT_AI_RANKING_WEIGHTS, **(json.loads(cached) if isinstance(cached, str) else cached)}
            cached = cache.get('ai_ranking_weights')
            if cached:
                return {**DEFAULT_AI_RANKING_WEIGHTS, **(json.loads(cached) if isinstance(cached, str) else cached)}
        except Exception:
            pass
        return {**DEFAULT_AI_RANKING_WEIGHTS, **configured}

    @classmethod
    def rank_articles(cls, articles: Iterable, *, user=None, base_scores: dict | None = None, explain: bool = False, variant: str | None = None) -> list[ArticleScore]:
        articles = list(articles)
        weights = cls.weights(variant)
        if not weights.get('enabled', True):
            return [ArticleScore(article, float((base_scores or {}).get(getattr(article, 'id', None), 0.0)), {'ai_disabled': True}) for article in articles]
        profile = InterestProfileService.profile_for_user(user)
        if profile is None:
            return [
                ArticleScore(article, float((base_scores or {}).get(getattr(article, 'id', None), 0.0)), {'cold_start_fallback': True} if explain else {})
                for article in sorted(
                    articles,
                    key=lambda item: float((base_scores or {}).get(getattr(item, 'id', None), 0.0)),
                    reverse=True,
                )
            ]
        signal_context = cls._bulk_signal_context(articles)
        scored = []
        for article in articles:
            base = float((base_scores or {}).get(article.id, 0.0))
            ai_score, breakdown = cls.score_article(article, profile=profile, user=user, weights=weights, signal_context=signal_context)
            total = base + (ai_score * float(weights.get('ai_weight', 1.0)))
            if explain:
                breakdown['base_score'] = round(base, 4)
                breakdown['ai_score'] = round(ai_score, 4)
                breakdown['total_score'] = round(total, 4)
            scored.append(ArticleScore(article=article, score=total, breakdown=breakdown if explain else {}))
        return sorted(scored, key=lambda item: (item.score, getattr(item.article, 'view_count', 0), getattr(item.article, 'published_at', None) or timezone.datetime.min.replace(tzinfo=timezone.utc)), reverse=True)

    @classmethod
    def score_article(cls, article, *, profile: UserInterestProfile | None, user=None, weights: dict | None = None, signal_context: dict | None = None) -> tuple[float, dict]:
        weights = weights or cls.weights()
        now = timezone.now()
        category_affinity = cls._weight(profile.category_weights if profile else {}, str(article.category_id))
        location_affinity = cls._location_affinity(article, profile)
        language_match = 1.0 if user and getattr(user, 'preferred_language', None) == getattr(article, 'language', None) else 0.0
        freshness = cls._freshness(article, now)
        trending = min(math.log1p(getattr(article, 'view_count', 0) or 0) / 10.0, 1.0)
        editorial = min(float(getattr(article, 'priority_score', 0.0) or 0.0) / 100.0, 1.0)
        breaking = 1.0 if getattr(article, 'is_breaking', False) else 0.0
        featured = 1.0 if getattr(article, 'is_featured', False) else 0.0
        historical_ctr_map = (signal_context or {}).get('historical_ctr', {})
        notification_engagement_map = (signal_context or {}).get('notification_engagement', {})
        historical_ctr = historical_ctr_map[article.id] if article.id in historical_ctr_map else cls._historical_ctr(article)
        notification_engagement = notification_engagement_map[article.id] if article.id in notification_engagement_map else cls._notification_engagement(article)
        search_engagement = cls._search_engagement(article, profile)
        breakdown = {
            'category_affinity': round(category_affinity, 4),
            'location_affinity': round(location_affinity, 4),
            'language_match': round(language_match, 4),
            'freshness': round(freshness, 4),
            'trending': round(trending, 4),
            'editorial_priority': round(editorial, 4),
            'breaking_boost': round(breaking, 4),
            'featured_boost': round(featured, 4),
            'historical_ctr': round(historical_ctr, 4),
            'notification_engagement': round(notification_engagement, 4),
            'search_engagement': round(search_engagement, 4),
        }
        score = sum(float(weights.get(key, 0.0)) * value for key, value in breakdown.items())
        return score, breakdown

    @staticmethod
    def _bulk_signal_context(articles: list) -> dict:
        article_ids = [article.id for article in articles if getattr(article, 'id', None)]
        if not article_ids:
            return {'historical_ctr': {}, 'notification_engagement': {}}
        historical_ctr = {}
        notification_engagement = {}
        try:
            from apps.articles.models import RecommendationStats
            rows = (
                RecommendationStats.objects
                .filter(article_id__in=article_ids)
                .values('article_id')
                .annotate(impressions_total=Sum('impressions'), clicks_total=Sum('clicks'))
            )
            for row in rows:
                impressions = float(row.get('impressions_total') or 0)
                clicks = float(row.get('clicks_total') or 0)
                historical_ctr[row['article_id']] = min(clicks / impressions, 1.0) if impressions else 0.0
        except Exception:
            historical_ctr = {}
        try:
            since = timezone.now() - timedelta(days=7)
            rows = (
                AnalyticsEvent.objects
                .filter(
                    article_id__in=article_ids,
                    event_type__in=[
                        AnalyticsEvent.EventType.NOTIFICATION_OPENED,
                        AnalyticsEvent.EventType.NOTIFICATION_DELIVERED,
                    ],
                    occurred_at__gte=since,
                )
                .values('article_id')
                .annotate(
                    opened=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED)),
                    delivered=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_DELIVERED)),
                )
            )
            for row in rows:
                delivered = float(row.get('delivered') or 0)
                opened = float(row.get('opened') or 0)
                notification_engagement[row['article_id']] = min(opened / delivered, 1.0) if delivered else 0.0
        except Exception:
            notification_engagement = {}
        return {
            'historical_ctr': historical_ctr,
            'notification_engagement': notification_engagement,
        }

    @staticmethod
    def _weight(weights: dict, key: str) -> float:
        value = float((weights or {}).get(key, 0.0) or 0.0)
        return min(value / 3.0, 1.0)

    @classmethod
    def _location_affinity(cls, article, profile: UserInterestProfile | None) -> float:
        if not profile:
            return 0.0
        candidates = []
        village = getattr(article, 'canonical_village', None)
        subdistrict = getattr(article, 'canonical_subdistrict', None) or getattr(village, 'subdistrict', None)
        district = getattr(article, 'canonical_district', None) or getattr(subdistrict, 'district', None)
        state = getattr(article, 'canonical_state', None) or getattr(district, 'state', None)
        for level, obj in (('village', village), ('subdistrict', subdistrict), ('district', district), ('state', state)):
            if obj:
                candidates.append(cls._weight(profile.location_weights, f'{level}:{obj.id}'))
        return max(candidates or [0.0])

    @staticmethod
    def _freshness(article, now) -> float:
        published_at = getattr(article, 'published_at', None) or getattr(article, 'created_at', None)
        if not published_at:
            return 0.0
        age_hours = max((now - published_at).total_seconds() / 3600.0, 0.0)
        return round(1.0 / (1.0 + age_hours / 24.0), 4)

    @staticmethod
    def _historical_ctr(article) -> float:
        try:
            from apps.articles.models import RecommendationStats
            stat = RecommendationStats.objects.filter(article=article).order_by('-date').first()
            if stat and stat.impressions:
                return min(float(stat.clicks) / float(stat.impressions), 1.0)
        except Exception:
            pass
        return 0.0

    @staticmethod
    def _notification_engagement(article) -> float:
        try:
            from apps.analytics.models import AnalyticsEvent
            since = timezone.now() - timedelta(days=7)
            opens = AnalyticsEvent.objects.filter(article=article, event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED, occurred_at__gte=since).count()
            delivered = AnalyticsEvent.objects.filter(article=article, event_type=AnalyticsEvent.EventType.NOTIFICATION_DELIVERED, occurred_at__gte=since).count()
            return min(float(opens) / float(delivered), 1.0) if delivered else 0.0
        except Exception:
            return 0.0

    @staticmethod
    def _search_engagement(article, profile: UserInterestProfile | None) -> float:
        if not profile or not profile.search_terms:
            return 0.0
        text = f'{getattr(article, "title", "")} {getattr(article, "summary", "")}'.lower()
        matches = [weight for term, weight in profile.search_terms.items() if term and term in text]
        return min(max(matches or [0.0]) / 3.0, 1.0)

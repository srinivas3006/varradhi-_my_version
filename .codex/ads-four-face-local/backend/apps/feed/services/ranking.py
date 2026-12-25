from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.ugc.services.feed_ranking_service import UGCFeedRankingService


class UnifiedRankingService:
    LIVE_BREAKING_SCORE = 800
    ARTICLE_PRIORITY_WEIGHT = 1
    CATEGORY_AFFINITY_SCORE = 900
    LANGUAGE_MATCH_SCORE = 250
    BOOKMARKED_CATEGORY_SCORE = 200

    @classmethod
    def rank(
        cls,
        items: list[dict],
        user=None,
        location: dict | None = None,
        scope: str = 'main',
    ) -> list[dict]:
        location = cls._location_for(user, location=location)
        profile = cls._interest_profile_for(user)
        category_preferences = cls._category_preferences_for(user)
        preferred_language = (getattr(user, 'preferred_language', '') or '').strip() if user and getattr(user, 'is_authenticated', False) else ''
        now = timezone.now()
        ranked = []
        for item in items:
            score = float(item.get('priority_score') or 0)
            score += cls._location_score(item, location)
            score += cls._personalization_score(
                item,
                profile=profile,
                category_preferences=category_preferences,
                preferred_language=preferred_language,
            )
            score += cls._source_bonus(item)
            score += cls._recency_score(item, now)
            ranked_item = dict(item)
            ranked_item['priority_score'] = int(score)
            ranked.append(ranked_item)
        return sorted(
            ranked,
            key=lambda item: cls._sort_key(item, scope=scope, now=now, location=location),
            reverse=True,
        )

    @staticmethod
    def _location_for(user, location: dict | None = None) -> dict:
        explicit = {
            key: (value or '').strip()
            for key, value in (location or {}).items()
            if key in {'village', 'subdistrict', 'district', 'city', 'state'}
        }
        if not user or not getattr(user, 'is_authenticated', False):
            return {
                'village': explicit.get('village', ''),
                'subdistrict': explicit.get('subdistrict', ''),
                'district': explicit.get('district') or explicit.get('city', ''),
                'state': explicit.get('state', ''),
            }
        try:
            from apps.accounts.location_profile_service import user_location_text
            canonical = user_location_text(user)
        except Exception:
            canonical = {}
        return {
            'village': explicit.get('village') or canonical.get('village') or (getattr(user, 'location_village', '') or '').strip(),
            'subdistrict': explicit.get('subdistrict') or canonical.get('subdistrict') or (getattr(user, 'location_subdistrict', '') or '').strip(),
            'district': explicit.get('district') or explicit.get('city') or canonical.get('district') or (getattr(user, 'location_district', '') or getattr(user, 'location_city', '') or '').strip(),
            'state': explicit.get('state') or canonical.get('state') or (getattr(user, 'location_state', '') or '').strip(),
        }

    @staticmethod
    def _interest_profile_for(user):
        if not user or not getattr(user, 'is_authenticated', False):
            return None
        try:
            from apps.analytics.personalization import InterestProfileService
            return InterestProfileService.profile_for_user(user)
        except Exception:
            return None

    @staticmethod
    def _category_preferences_for(user) -> dict:
        if not user or not getattr(user, 'is_authenticated', False):
            return {}
        try:
            preference = getattr(user, 'preference', None)
            return getattr(preference, 'category_weights', None) or {}
        except Exception:
            return {}

    @classmethod
    def _personalization_score(cls, item: dict, *, profile, category_preferences: dict, preferred_language: str) -> int:
        metadata = item.get('metadata') or {}
        score = 0.0
        category_slug = str(metadata.get('category_slug') or metadata.get('category') or '').strip()
        category_id = str(metadata.get('category_id') or '').strip()

        if category_slug and category_slug in category_preferences:
            try:
                score += min(float(category_preferences[category_slug]) / 10.0, 1.0) * cls.CATEGORY_AFFINITY_SCORE
            except (TypeError, ValueError):
                pass

        if profile:
            try:
                category_weight = float((profile.category_weights or {}).get(category_id, 0.0) or 0.0)
                score += min(category_weight / 3.0, 1.0) * cls.CATEGORY_AFFINITY_SCORE
            except (TypeError, ValueError):
                pass

        if preferred_language and cls._same(metadata.get('language'), preferred_language):
            score += cls.LANGUAGE_MATCH_SCORE

        if metadata.get('is_bookmarked'):
            score += cls.BOOKMARKED_CATEGORY_SCORE

        return int(score)

    @classmethod
    def _location_score(cls, item: dict, location: dict) -> int:
        if not location:
            return 0
        if location.get('village') and cls._same(item.get('village'), location['village']):
            return UGCFeedRankingService.VILLAGE_SCORE
        if location.get('subdistrict') and cls._same(item.get('subdistrict'), location['subdistrict']):
            return UGCFeedRankingService.SUBDISTRICT_SCORE
        if location.get('district') and cls._same(item.get('district'), location['district']):
            return UGCFeedRankingService.DISTRICT_SCORE
        if location.get('state') and cls._same(item.get('state'), location['state']):
            return UGCFeedRankingService.STATE_SCORE
        return 0

    @classmethod
    def _source_bonus(cls, item: dict) -> int:
        metadata = item.get('metadata') or {}
        bonus = 0
        if item.get('type') == 'live' or metadata.get('is_breaking'):
            bonus += cls.LIVE_BREAKING_SCORE
        if item.get('type') == 'ugc' and int(item.get('trust_score') or 0) >= 50:
            bonus += UGCFeedRankingService.TRUST_SCORE
        return bonus

    @staticmethod
    def _recency_score(item: dict, now) -> int:
        created_at = item.get('created_at')
        if not created_at:
            return 0
        try:
            if timezone.is_naive(created_at):
                created_at = timezone.make_aware(created_at, timezone.get_current_timezone())
            if created_at >= now - timedelta(hours=24):
                return UGCFeedRankingService.RECENCY_SCORE
        except Exception:
            return 0
        return 0

    @staticmethod
    def _same(left, right) -> bool:
        return (left or '').strip().lower() == (right or '').strip().lower()

    @classmethod
    def _sort_key(cls, item: dict, *, scope: str, now, location: dict | None = None):
        created_at = item.get('created_at') or timezone.datetime.min.replace(tzinfo=timezone.utc)
        if scope != 'local':
            freshness_rank = cls._freshness_rank(item, created_at=created_at, now=now)
            if freshness_rank == 1:
                return (
                    freshness_rank,
                    created_at,
                    cls._location_score(item, location or {}),
                    str(item.get('id') or ''),
                )
            return (
                freshness_rank,
                int(item.get('priority_score') or 0),
                created_at,
                str(item.get('id') or ''),
            )
        return (int(item.get('priority_score') or 0), created_at, str(item.get('id') or ''))

    @staticmethod
    def _freshness_rank(item: dict, *, created_at, now) -> int:
        if item.get('type') == 'live':
            return 4
        try:
            if timezone.is_naive(created_at):
                created_at = timezone.make_aware(created_at, timezone.get_current_timezone())
            age = now - created_at
            if age <= timedelta(hours=24):
                return 3
            if age <= timedelta(days=3):
                return 2
        except Exception:
            return 0
        return 1

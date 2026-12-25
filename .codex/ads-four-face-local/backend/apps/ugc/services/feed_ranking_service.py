from datetime import timedelta

from django.conf import settings
from django.db.models import Case, IntegerField, Q, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone


def _slug(value: str) -> str:
    return (value or '').strip().lower().replace(' ', '-')


def _canonical_location_q(paths: tuple[str, ...], value: str) -> Q:
    value = (value or '').strip()
    if not value:
        return Q(pk__isnull=True)
    slug = _slug(value)
    query = Q(pk__isnull=True)
    for path in paths:
        query |= Q(**{f'{path}__name_en__iexact': value})
        query |= Q(**{f'{path}__name_te__iexact': value})
        query |= Q(**{f'{path}__slug__iexact': slug})
    return query


def canonical_state_q(value: str) -> Q:
    return _canonical_location_q((
        'canonical_state',
        'canonical_district__state',
        'canonical_subdistrict__district__state',
        'canonical_village__subdistrict__district__state',
    ), value)


def canonical_district_q(value: str) -> Q:
    return _canonical_location_q((
        'canonical_district',
        'canonical_subdistrict__district',
        'canonical_village__subdistrict__district',
    ), value)


def canonical_subdistrict_q(value: str) -> Q:
    return _canonical_location_q((
        'canonical_subdistrict',
        'canonical_village__subdistrict',
    ), value)


def canonical_village_q(value: str) -> Q:
    return _canonical_location_q(('canonical_village',), value)


class UGCFeedRankingService:
    VILLAGE_SCORE = 3000
    SUBDISTRICT_SCORE = 2500
    DISTRICT_SCORE = 1800
    STATE_SCORE = 1200
    BREAKING_SCORE = 800
    TRUST_SCORE = 500
    RECENCY_SCORE = 200

    @classmethod
    def rank_queryset(
        cls,
        queryset,
        user=None,
        location: dict | None = None,
        scope: str = 'main',
    ):
        location = cls._location_for(user, location=location)
        recent_since = timezone.now() - timedelta(hours=int(getattr(settings, 'UGC_FEED_RECENCY_HOURS', 24)))
        three_days_since = timezone.now() - timedelta(days=3)
        trusted_threshold = int(getattr(settings, 'UGC_TRUSTED_SCORE_THRESHOLD', 50))

        village_q = canonical_village_q(location.get('village')) | Q(village__iexact=location.get('village')) if location.get('village') else Q(pk__isnull=True)
        subdistrict_q = canonical_subdistrict_q(location.get('subdistrict')) | Q(subdistrict__iexact=location.get('subdistrict')) if location.get('subdistrict') else Q(pk__isnull=True)
        district_q = canonical_district_q(location.get('district')) | Q(district__iexact=location.get('district')) if location.get('district') else Q(pk__isnull=True)
        state_q = canonical_state_q(location.get('state')) | Q(state__iexact=location.get('state')) if location.get('state') else Q(pk__isnull=True)

        return queryset.annotate(
            village_score=Case(
                When(village_q, then=Value(cls.VILLAGE_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            subdistrict_score=Case(
                When(subdistrict_q, then=Value(cls.SUBDISTRICT_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            district_score=Case(
                When(district_q, then=Value(cls.DISTRICT_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            state_score=Case(
                When(state_q, then=Value(cls.STATE_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            breaking_score=Case(
                When(media_metadata__is_breaking=True, then=Value(cls.BREAKING_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            trust_score_bonus=Case(
                When(user__ugc_profile__trust_score__gte=trusted_threshold, then=Value(cls.TRUST_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            recency_score=Case(
                When(created_at__gte=recent_since, then=Value(cls.RECENCY_SCORE)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            freshness_priority=Case(
                When(created_at__gte=recent_since, then=Value(0)),
                When(created_at__gte=three_days_since, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            ),
        ).annotate(
            public_published_at=Coalesce('published_at', 'created_at'),
            priority_score=(
                Coalesce('village_score', Value(0))
                + Coalesce('subdistrict_score', Value(0))
                + Coalesce('district_score', Value(0))
                + Coalesce('state_score', Value(0))
                + Coalesce('breaking_score', Value(0))
                + Coalesce('trust_score_bonus', Value(0))
                + Coalesce('recency_score', Value(0))
            )
        ).order_by('-public_published_at', '-created_at', '-id')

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
            'district': explicit.get('district') or explicit.get('city') or canonical.get('district') or (getattr(user, 'location_district', '') or '').strip(),
            'state': explicit.get('state') or canonical.get('state') or (getattr(user, 'location_state', '') or '').strip(),
        }

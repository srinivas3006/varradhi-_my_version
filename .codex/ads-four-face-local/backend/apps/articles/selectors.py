"""
All article read queries.
Optimized with select_related, prefetch_related, and annotations.
No business logic â€” only data retrieval.
"""
import logging

from django.db.models import (
    Case,
    Count,
    Exists,
    ExpressionWrapper,
    F,
    FloatField,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
    Prefetch,
)
from django.db.models.functions import Coalesce, Extract, Least, Now
from django.utils import timezone
from django.db.models import IntegerField
from django.db.models import Value as V

from .models import Article, ArticleComment, ArticleMedia, Blog, EPaper, LiveNews

logger = logging.getLogger(__name__)


def _apply_personalization_score(qs, user):
    today = timezone.localdate()
    yesterday = today - timezone.timedelta(days=1)

    # annotate freshness bucket: 1=today,2=yesterday,3=older
    qs = qs.annotate(
        freshness_priority=Case(
            When(published_at__date=today, then=Value(1)),
            When(published_at__date=yesterday, then=Value(2)),
            default=Value(3),
            output_field=IntegerField(),
        )
    )

    if not user or not user.is_authenticated:
        return qs.annotate(feed_score=Coalesce(F('priority_score'), Value(0.0))).order_by('-published_at', '-created_at', '-id')

    preference = getattr(user, 'preference', None)
    if not preference or not preference.category_weights:
        return qs.annotate(feed_score=Coalesce(F('priority_score'), Value(0.0))).order_by('-published_at', '-created_at', '-id')

    weights = preference.category_weights
    whens = [
        When(category__slug=slug, then=Value(float(weight)))
        for slug, weight in weights.items()
    ]

    category_weight_expr = Case(
        *whens,
        default=Value(0.0),
        output_field=FloatField(),
    )

    age_seconds = Coalesce(
        Extract(Now() - F('published_at'), 'epoch'),
        Value(0.0),
    )
    recency_score_expr = ExpressionWrapper(
        Value(1.0) / (Value(1.0) + (age_seconds / Value(86400.0))),
        output_field=FloatField(),
    )
    popularity_score_expr = Least(
        Coalesce(F('view_count'), Value(0.0)) / Value(10000.0),
        Value(1.0),
    )

    score_expr = ExpressionWrapper(
        (category_weight_expr * Value(0.5))
        + (recency_score_expr * Value(0.3))
        + (popularity_score_expr * Value(0.2)),
        output_field=FloatField(),
    )

    return qs.annotate(feed_score=score_expr).order_by('-published_at', '-created_at', '-id')


def _category_preference_case(user):
    try:
        preference = getattr(user, 'preference', None)
        weights = getattr(preference, 'category_weights', None) or {}
    except Exception:
        weights = {}
    whens = []
    for slug, weight in weights.items():
        try:
            whens.append(When(category__slug=slug, then=Value(float(weight))))
        except (TypeError, ValueError):
            continue
    return Case(*whens, default=Value(0.0), output_field=FloatField()) if whens else Value(0.0)


def _bookmarked_category_case(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return Value(0.0)
    try:
        from apps.bookmarks.models import Bookmark
        category_ids = list(
            Bookmark.objects.filter(user=user)
            .values_list('article__category_id', flat=True)
            .distinct()
        )
    except Exception:
        category_ids = []
    if not category_ids:
        return Value(0.0)
    return Case(
        *[When(category_id=category_id, then=Value(1.0)) for category_id in category_ids if category_id],
        default=Value(0.0),
        output_field=FloatField(),
    )


def _reading_history_case(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return Value(0.0)
    try:
        from .models import ReadingHistory
        since = timezone.now() - timezone.timedelta(days=30)
        rows = (
            ReadingHistory.objects.filter(user=user, created_at__gte=since)
            .values('article__category_id')
            .annotate(total=Count('id'))
            .order_by('-total')[:10]
        )
        whens = [
            When(category_id=row['article__category_id'], then=Value(float(min(row['total'], 10)) / 10.0))
            for row in rows
            if row.get('article__category_id')
        ]
    except Exception:
        whens = []
    return Case(*whens, default=Value(0.0), output_field=FloatField()) if whens else Value(0.0)



def _location_slug(value: str) -> str:
    return (value or '').strip().lower().replace(' ', '-')


def _canonical_location_q(paths: tuple[str, ...], value: str) -> Q:
    value = (value or '').strip()
    if not value:
        return Q(pk__isnull=True)
    slug = _location_slug(value)
    q = Q(pk__isnull=True)
    for path in paths:
        q |= Q(**{f'{path}__name_en__iexact': value})
        q |= Q(**{f'{path}__name_te__iexact': value})
        q |= Q(**{f'{path}__slug__iexact': slug})
    return q


def _canonical_state_q(value: str) -> Q:
    return _canonical_location_q((
        'canonical_state',
        'canonical_district__state',
        'canonical_subdistrict__district__state',
        'canonical_village__subdistrict__district__state',
    ), value)


def _canonical_district_q(value: str) -> Q:
    return _canonical_location_q((
        'canonical_district',
        'canonical_subdistrict__district',
        'canonical_village__subdistrict__district',
    ), value)


def _canonical_subdistrict_q(value: str) -> Q:
    return _canonical_location_q((
        'canonical_subdistrict',
        'canonical_village__subdistrict',
    ), value)


def _canonical_village_q(value: str) -> Q:
    return _canonical_location_q(('canonical_village',), value)


def _article_state_q(value: str) -> Q:
    if not (value or '').strip():
        return Q(pk__isnull=True)
    return _canonical_state_q(value) | Q(state__iexact=value)


def _article_district_q(value: str) -> Q:
    if not (value or '').strip():
        return Q(pk__isnull=True)
    return _canonical_district_q(value) | Q(district__iexact=value)


def _article_subdistrict_q(value: str) -> Q:
    if not (value or '').strip():
        return Q(pk__isnull=True)
    return _canonical_subdistrict_q(value) | Q(metadata__subdistrict__iexact=value)


def _article_village_q(value: str) -> Q:
    if not (value or '').strip():
        return Q(pk__isnull=True)
    return _canonical_village_q(value) | Q(metadata__village__iexact=value)


def _article_without_subdistrict_q() -> Q:
    return (
        Q(canonical_subdistrict__isnull=True)
        & Q(canonical_village__isnull=True)
        & (Q(metadata__subdistrict='') | ~Q(metadata__has_key='subdistrict'))
    )


def _article_without_village_q() -> Q:
    return (
        Q(canonical_village__isnull=True)
        & (Q(metadata__village='') | ~Q(metadata__has_key='village'))
    )


def _article_city_q(value: str) -> Q:
    if not (value or '').strip():
        return Q(pk__isnull=True)
    return _canonical_district_q(value) | Q(metadata__city__iexact=value) | Q(district__iexact=value)


def _user_canonical_location_text(user) -> dict[str, str]:
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    try:
        from apps.accounts.location_profile_service import user_location_text
        return user_location_text(user)
    except Exception:
        return {}


def _resolved_feed_location(user=None, *, state=None, district=None, city=None, village=None, subdistrict=None) -> dict[str, str]:
    user_location = _user_canonical_location_text(user)
    resolved = {
        'state': (state or '').strip(),
        'district': (district or city or '').strip(),
        'city': (city or '').strip(),
        'village': (village or '').strip(),
        'subdistrict': (subdistrict or '').strip(),
    }
    if user and getattr(user, 'is_authenticated', False):
        if not resolved['state']:
            resolved['state'] = (user_location.get('state') or getattr(user, 'location_state', '') or '').strip()
        if not resolved['district']:
            resolved['district'] = (
                user_location.get('district')
                or getattr(user, 'location_district', '')
                or getattr(user, 'location_city', '')
                or ''
            ).strip()
        if not resolved['city']:
            resolved['city'] = (user_location.get('district') or getattr(user, 'location_city', '') or '').strip()
        if not resolved['village']:
            resolved['village'] = (user_location.get('village') or getattr(user, 'location_village', '') or '').strip()
        if not resolved['subdistrict']:
            resolved['subdistrict'] = (user_location.get('subdistrict') or getattr(user, 'location_subdistrict', '') or '').strip()
    return resolved


def article_visibility_q(user=None, location: dict | None = None) -> Q:
    resolved = _resolved_feed_location(
        user=user,
        state=(location or {}).get('state'),
        district=(location or {}).get('district'),
        city=(location or {}).get('city'),
        village=(location or {}).get('village'),
        subdistrict=(location or {}).get('subdistrict'),
    )
    state = resolved.get('state') or ''
    district = resolved.get('district') or ''
    city = resolved.get('city') or ''
    village = resolved.get('village') or ''
    subdistrict = resolved.get('subdistrict') or ''

    inferred_level_q = Q(coverage_level=Article.CoverageLevel.GLOBAL) | Q(coverage_level__isnull=True) | Q(coverage_level='')
    no_location_q = (
        (Q(state__isnull=True) | Q(state=''))
        & (Q(district__isnull=True) | Q(district=''))
        & Q(canonical_state__isnull=True)
        & Q(canonical_district__isnull=True)
        & Q(canonical_subdistrict__isnull=True)
        & Q(canonical_village__isnull=True)
    )
    no_district_or_local_q = (
        (Q(district__isnull=True) | Q(district=''))
        & Q(canonical_district__isnull=True)
        & Q(canonical_subdistrict__isnull=True)
        & Q(canonical_village__isnull=True)
    )
    visible_q = inferred_level_q & no_location_q

    if state:
        state_reach_q = Q(coverage_level=Article.CoverageLevel.STATE) | (inferred_level_q & no_district_or_local_q)
        visible_q |= state_reach_q & _article_state_q(state)

    if district:
        district_match = _article_district_q(district)
        if state:
            district_match &= _article_state_q(state)
        visible_q |= (Q(coverage_level=Article.CoverageLevel.DISTRICT) | inferred_level_q) & district_match

    local_level_q = Q(coverage_level=Article.CoverageLevel.LOCAL) | inferred_level_q
    local_match = Q(pk__isnull=True)
    if village:
        # Older local articles may only carry district data. Keep those
        # eligible while exact canonical/metadata/text matches rank higher.
        local_match = _article_village_q(village) | _article_without_village_q()
        if state:
            local_match &= _article_state_q(state)
        if district:
            local_match &= _article_district_q(district)
    elif subdistrict:
        local_match = _article_without_village_q() & (
            _article_subdistrict_q(subdistrict) | _article_without_subdistrict_q()
        )
        if state:
            local_match &= _article_state_q(state)
        if district:
            local_match &= _article_district_q(district)
    elif city:
        local_match = _article_city_q(city)
        if state:
            local_match &= _article_state_q(state)
    visible_q |= local_level_q & local_match

    return visible_q


def get_feed_queryset(
    user=None,
    language: str = 'en',
    category_slug: str = None,
    state: str | None = None,
    district: str | None = None,
    city: str | None = None,
    village: str | None = None,
    subdistrict: str | None = None,
    breaking: bool | None = None,
    scope: str = 'main',
):
    """
    Core feed query â€” the most performance-critical query in the system.
    """
    from apps.bookmarks.models import Bookmark

    qs = (
        Article.objects
        .filter(status=Article.StatusChoice.PUBLISHED, deleted_at__isnull=True, published_at__isnull=False)
        .select_related('category', 'author')
        .prefetch_related(Prefetch('media_items', queryset=ArticleMedia.objects.order_by('sort_order', 'created_at', 'id')))
        .only(
            'id',
            'title',
            'slug',
            'summary',
            'thumbnail_url',
            'media_type',
            'video_url',
            'video_duration_seconds',
            'language',
            'is_featured',
            'is_breaking',
            'read_time_minutes',
            'view_count',
            'like_count',
            'dislike_count',
            'comment_count',
            'published_at',
            'created_at',
            'source_name',
            'source_logo_url',
            'state',
            'district',
            'is_regional',
            'priority_score',
            'location_tags',
            'coverage_level',
            'metadata',
            'category__id',
            'category__name',
            'category__slug',
            'category__name_translations',
            'category__icon_url',
            'category__color_hex',
            'category__sort_order',
            'author__id',
            'author__full_name',
            'author__email',
        )
    )

    if language and language != 'all':
        qs = qs.filter(language=language)

    if category_slug:
        qs = qs.filter(category__slug=category_slug)

    if breaking is not None:
        qs = qs.filter(is_breaking=bool(breaking))

    resolved_location = _resolved_feed_location(
        user=user,
        state=state,
        district=district,
        city=city,
        village=village,
        subdistrict=subdistrict,
    )
    if scope == 'main':
        qs = qs.filter(article_visibility_q(user=user, location=resolved_location))
    elif scope == 'local':
        qs = qs.filter(article_visibility_q(user=user, location=resolved_location))

    # Location-aware boosts: annotate matches and combine with priority_score
    try:
        # If client did not pass explicit state/district, prefer authenticated user's last-known location
        state_param = resolved_location['state']
        district_param = resolved_location['district']
        user_location = _user_canonical_location_text(user)
        user_country = getattr(user, 'location_country', None) if user and getattr(user, 'is_authenticated', False) else None
        # Determine params: prefer explicit query params, else authenticated user's last-known values
        village_param = resolved_location['village']
        subdistrict_param = resolved_location['subdistrict']
        city_param = resolved_location['city'] or district_param
        try:
            if user and getattr(user, 'is_authenticated', False):
                if not village_param:
                    village_param = (user_location.get('village') or getattr(user, 'location_village', '') or '').strip()
                if not subdistrict_param:
                    subdistrict_param = (user_location.get('subdistrict') or getattr(user, 'location_subdistrict', '') or '').strip()
                if not city_param:
                    city_param = (user_location.get('district') or getattr(user, 'location_city', '') or '').strip()
        except Exception:
            pass

        def _text_match_q(value: str):
            if not value:
                return Q(pk__isnull=True)
            return Q(title__icontains=value) | Q(summary__icontains=value) | Q(content__icontains=value)

        def _tag_match_q(value: str):
            if not value:
                return Q(pk__isnull=True)
            try:
                from django.db import connection as _conn_for_local_tags
                if _conn_for_local_tags.vendor == 'postgresql':
                    return Q(location_tags__contains=[value])
            except Exception:
                pass
            return Q(pk__isnull=True)

        if scope == 'local':
            if district_param:
                district_canonical_q = _canonical_district_q(district_param)
                qs = qs.filter(
                    district_canonical_q
                    | Q(district__iexact=district_param)
                    | Q(canonical_subdistrict__district__name_en__iexact=district_param)
                    | Q(canonical_village__subdistrict__district__name_en__iexact=district_param)
                    | _tag_match_q(district_param)
                    | _text_match_q(district_param)
                )
                if state_param:
                    qs = qs.filter(_canonical_state_q(state_param) | Q(state__iexact=state_param) | _tag_match_q(state_param))
            elif city_param:
                city_canonical_q = _canonical_district_q(city_param)
                qs = qs.filter(
                    city_canonical_q
                    | Q(metadata__city__iexact=city_param)
                    | Q(district__iexact=city_param)
                    | _tag_match_q(city_param)
                    | _text_match_q(city_param)
                )
                if state_param:
                    qs = qs.filter(_canonical_state_q(state_param) | Q(state__iexact=state_param) | _tag_match_q(state_param))
            elif district_param:
                district_canonical_q = _canonical_district_q(district_param)
                qs = qs.filter(
                    district_canonical_q
                    | Q(district__iexact=district_param)
                    | _tag_match_q(district_param)
                    | _text_match_q(district_param)
                )
                if state_param:
                    qs = qs.filter(_canonical_state_q(state_param) | Q(state__iexact=state_param) | _tag_match_q(state_param))
            elif state_param:
                qs = qs.filter(_canonical_state_q(state_param) | Q(state__iexact=state_param) | _tag_match_q(state_param))
            else:
                qs = qs.none()
            qs = qs.filter(
                Q(coverage_level=Article.CoverageLevel.DISTRICT)
                | Q(coverage_level=Article.CoverageLevel.LOCAL)
                | Q(coverage_level=Article.CoverageLevel.GLOBAL)
                | Q(coverage_level__isnull=True)
                | Q(coverage_level='')
            )

        # district / state match flags (1.0 or 0.0)
        if district_param:
            district_text_q = Q(title__icontains=district_param) | Q(summary__icontains=district_param) | Q(content__icontains=district_param)
            qs = qs.annotate(
                _district_match=Case(
                    When(_canonical_district_q(district_param) | Q(district__iexact=district_param) | district_text_q, then=Value(1.0)),
                    default=Value(0.0),
                    output_field=FloatField(),
                )
            )
        else:
            qs = qs.annotate(_district_match=Value(0.0))

        if state_param:
            qs = qs.annotate(
                _state_match=Case(When(_canonical_state_q(state_param) | Q(state__iexact=state_param), then=Value(1.0)), default=Value(0.0), output_field=FloatField())
            )
        else:
            qs = qs.annotate(_state_match=Value(0.0))
        # city / village params derived from user if not explicitly provided
        try:
            if user and getattr(user, 'is_authenticated', False):
                if not city_param:
                    city_param = (user_location.get('district') or getattr(user, 'location_city', '') or '').strip()
                if not village_param:
                    village_param = (user_location.get('village') or getattr(user, 'location_village', '') or '').strip()
        except Exception:
            pass

        # Tag-based match: check whether `location_tags` JSONField contains the
        # requested district or state. Only enable the JSON containment lookup
        # on PostgreSQL backends where it's supported; fallback to 0.0 on other DBs.
        from django.db import connection as _dj_connection
        if _dj_connection.vendor == 'postgresql':
            # tag-based matches (location_tags JSON contains)
            if district_param:
                district_tag_q = Q(location_tags__contains=[district_param])
            else:
                district_tag_q = Q(pk__isnull=True)

            if state_param:
                state_tag_q = Q(location_tags__contains=[state_param])
            else:
                state_tag_q = Q(pk__isnull=True)

            if city_param:
                city_tag_q = Q(location_tags__contains=[city_param])
                city_text_q = Q(title__icontains=city_param) | Q(summary__icontains=city_param) | Q(content__icontains=city_param)
                city_canonical_q = _canonical_district_q(city_param)
            else:
                city_tag_q = Q(pk__isnull=True)
                city_text_q = Q(pk__isnull=True)
                city_canonical_q = Q(pk__isnull=True)

            if village_param:
                village_tag_q = Q(location_tags__contains=[village_param])
                village_text_q = Q(title__icontains=village_param) | Q(summary__icontains=village_param) | Q(content__icontains=village_param)
                village_canonical_q = _canonical_village_q(village_param)
            else:
                village_tag_q = Q(pk__isnull=True)
                village_text_q = Q(pk__isnull=True)
                village_canonical_q = Q(pk__isnull=True)

            if subdistrict_param:
                subdistrict_tag_q = Q(location_tags__contains=[subdistrict_param])
                subdistrict_text_q = Q(title__icontains=subdistrict_param) | Q(summary__icontains=subdistrict_param) | Q(content__icontains=subdistrict_param)
                subdistrict_canonical_q = _canonical_subdistrict_q(subdistrict_param)
            else:
                subdistrict_tag_q = Q(pk__isnull=True)
                subdistrict_text_q = Q(pk__isnull=True)
                subdistrict_canonical_q = Q(pk__isnull=True)

            qs = qs.annotate(
                _tag_match=Case(
                    When(district_tag_q, then=Value(1.0)),
                    When(state_tag_q, then=Value(1.0)),
                    default=Value(0.0),
                    output_field=FloatField(),
                ),
                _city_match=Case(When(city_canonical_q | city_tag_q | city_text_q, then=Value(1.0)), default=Value(0.0), output_field=FloatField()),
                _village_match=Case(When(village_canonical_q | village_tag_q | village_text_q, then=Value(1.0)), default=Value(0.0), output_field=FloatField()),
                _subdistrict_match=Case(When(subdistrict_canonical_q | subdistrict_tag_q | subdistrict_text_q, then=Value(1.0)), default=Value(0.0), output_field=FloatField()),
            )
        else:
            # Fallback for DBs without JSONB containment: use simple icontains on title/summary
            city_q = Q(pk__isnull=True)
            village_q = Q(pk__isnull=True)
            if city_param:
                city_q = _canonical_district_q(city_param) | Q(title__icontains=city_param) | Q(summary__icontains=city_param) | Q(content__icontains=city_param)
            if village_param:
                village_q = _canonical_village_q(village_param) | Q(title__icontains=village_param) | Q(summary__icontains=village_param) | Q(content__icontains=village_param)
            subdistrict_q = Q(pk__isnull=True)
            if subdistrict_param:
                subdistrict_q = _canonical_subdistrict_q(subdistrict_param) | Q(title__icontains=subdistrict_param) | Q(summary__icontains=subdistrict_param) | Q(content__icontains=subdistrict_param)

            qs = qs.annotate(
                _tag_match=Value(0.0),
                _city_match=Case(When(city_q, then=Value(1.0)), default=Value(0.0), output_field=FloatField()),
                _village_match=Case(When(village_q, then=Value(1.0)), default=Value(0.0), output_field=FloatField()),
                _subdistrict_match=Case(When(subdistrict_q, then=Value(1.0)), default=Value(0.0), output_field=FloatField()),
            )

        # country match (checks metadata.country if present)
        if user_country:
            qs = qs.annotate(
                _country_match=Case(When(metadata__country__iexact=user_country, then=Value(1.0)), default=Value(0.0), output_field=FloatField())
            )
        else:
            qs = qs.annotate(_country_match=Value(0.0))

        # recency score normalized 0..1 where newer -> closer to 1
        try:
            from django.db import connection as _dj_conn_for_recency
            if _dj_conn_for_recency.vendor == 'sqlite':
                recency_score_expr = Value(0.0)
            else:
                age_seconds = Coalesce(Extract(Now() - F('published_at'), 'epoch'), Value(0.0))
                recency_score_expr = ExpressionWrapper(Value(1.0) / (Value(1.0) + (age_seconds / Value(86400.0))), output_field=FloatField())
        except Exception:
            # Worst-case: fallback to zero recency
            recency_score_expr = Value(0.0)

        # Weights per product requirements (production-safe, applied at query-time):
        # village: +2500, city: +1800, district: +1500, tag: +1000, state: +700, country: +400, breaking: +300, recency: up to +200
        # Hierarchical exclusivity: higher-granularity matches suppress lower ones,
        # ensuring village > city > district > tag > state > country.
        one = Value(1.0)
        village = F('_village_match')
        subdistrict = F('_subdistrict_match')
        city = F('_city_match')
        district_f = F('_district_match')
        tag = F('_tag_match')
        state_f = F('_state_match')
        country_f = F('_country_match')

        category_pref = _category_preference_case(user)
        bookmarked_category = _bookmarked_category_case(user)
        reading_history = _reading_history_case(user)
        featured = Case(When(is_featured=True, then=Value(1.0)), default=Value(0.0), output_field=FloatField())
        breaking_expr = Case(When(is_breaking=True, then=Value(1.0)), default=Value(0.0), output_field=FloatField())
        popularity_score_expr = Least(Coalesce(F('view_count'), Value(0.0)) / Value(10000.0), Value(1.0))

        from apps.articles.models import RecommendationStats
        today_for_stats = timezone.localdate()
        stats_qs = RecommendationStats.objects.filter(date=today_for_stats, article_id=OuterRef('pk'))
        rec_clicks = Coalesce(Subquery(stats_qs.values('clicks')[:1], output_field=IntegerField()), Value(0))
        rec_dwell = Coalesce(Subquery(stats_qs.values('dwell_seconds')[:1], output_field=IntegerField()), Value(0))
        rec_click_score = Least(ExpressionWrapper(rec_clicks / Value(100.0), output_field=FloatField()), Value(1.0))
        rec_dwell_score = Least(ExpressionWrapper(rec_dwell / Value(3600.0), output_field=FloatField()), Value(1.0))

        combined_score = ExpressionWrapper(
            Coalesce(F('priority_score'), Value(0.0))
            + (village * Value(2500.0))
            + ((one - village) * subdistrict * Value(2100.0))
            + ((one - village) * (one - subdistrict) * city * Value(1800.0))
            + ((one - village) * (one - subdistrict) * (one - city) * district_f * Value(1500.0))
            + ((one - village) * (one - subdistrict) * (one - city) * (one - district_f) * tag * Value(1000.0))
            + ((one - village) * (one - subdistrict) * (one - city) * (one - district_f) * (one - tag) * state_f * Value(700.0))
            + ((one - village) * (one - subdistrict) * (one - city) * (one - district_f) * (one - tag) * (one - state_f) * country_f * Value(400.0))
            + (category_pref * Value(450.0))
            + (bookmarked_category * Value(350.0))
            + (reading_history * Value(300.0))
            + (breaking_expr * Value(300.0))
            + (featured * Value(150.0))
            + (rec_click_score * Value(200.0))
            + (rec_dwell_score * Value(150.0))
            + (popularity_score_expr * Value(120.0))
            + (recency_score_expr * Value(200.0)),
            output_field=FloatField(),
        )

        qs = qs.annotate(feed_score=combined_score)
        # annotate freshness priority (today/yesterday/older)
        today = timezone.localdate()
        yesterday = today - timezone.timedelta(days=1)
        three_days_ago = today - timezone.timedelta(days=3)
        qs = qs.annotate(
            freshness_priority=Case(
                When(published_at__date=today, then=Value(0)),
                When(published_at__date=yesterday, then=Value(1)),
                When(published_at__date__gte=three_days_ago, then=Value(2)),
                default=Value(3),
                output_field=IntegerField(),
            )
        )
        if user and user.is_authenticated:
            qs = qs.annotate(
                is_bookmarked=Exists(
                    Bookmark.objects.filter(
                        user=user,
                        article_id=OuterRef('pk'),
                    )
                )
            )
        else:
            qs = qs.annotate(is_bookmarked=Value(False))
        qs = qs.order_by('-published_at', '-created_at', '-id')
        return qs
    except Exception:
        # fallback to default behavior on any error
        return _apply_personalization_score(qs, user)


def get_article_detail(slug: str, user=None):
    """
    Single article with full content.
    """
    from apps.bookmarks.models import Bookmark

    try:
        qs = (
            Article.objects
            .filter(slug=slug, status=Article.StatusChoice.PUBLISHED)
            .select_related('category', 'author')
            .prefetch_related(Prefetch('media_items', queryset=ArticleMedia.objects.order_by('sort_order', 'created_at', 'id')))
        )

        if user and user.is_authenticated:
            qs = qs.annotate(
                is_bookmarked=Exists(
                    Bookmark.objects.filter(
                        user=user,
                        article_id=OuterRef('pk'),
                    )
                )
            )

        return qs.get()

    except Article.DoesNotExist:
        return None


def get_public_article_for_comments(article_id: str):
    return (
        Article.objects
        .filter(
            id=article_id,
            status=Article.StatusChoice.PUBLISHED,
            deleted_at__isnull=True,
            published_at__isnull=False,
        )
        .first()
    )


def get_article_comments_queryset(article_id: str, user=None):
    author_id = getattr(user, 'id', None) if user and getattr(user, 'is_authenticated', False) else None
    public_q = Q(status=ArticleComment.Status.PUBLISHED, deleted_at__isnull=True)
    author_q = Q(pk__isnull=True)
    if author_id:
        author_q = Q(author_id=author_id, status__in=[
            ArticleComment.Status.PENDING,
            ArticleComment.Status.HELD,
        ], deleted_at__isnull=True)

    reply_visible_q = public_q | author_q
    replies = (
        ArticleComment.objects
        .filter(reply_visible_q)
        .select_related('author')
        .order_by('created_at', 'id')
    )

    deleted_parent_with_public_replies = Q(
        status=ArticleComment.Status.DELETED,
        replies__status=ArticleComment.Status.PUBLISHED,
        replies__deleted_at__isnull=True,
    )

    return (
        ArticleComment.objects
        .filter(article_id=article_id, parent__isnull=True)
        .filter(public_q | author_q | deleted_parent_with_public_replies)
        .select_related('article', 'author')
        .prefetch_related(Prefetch('replies', queryset=replies, to_attr='visible_replies'))
        .distinct()
        .order_by('-created_at', '-id')
    )


def get_featured_articles(language: str = 'en', limit: int = 5):
    today = timezone.localdate()
    yesterday = today - timezone.timedelta(days=1)
    return (
        Article.objects
        .filter(
            status=Article.StatusChoice.PUBLISHED,
            is_featured=True,
            language=language,
        )
        .select_related('category')
        .only(
            'id',
            'title',
            'slug',
            'summary',
            'thumbnail_url',
            'media_type',
            'video_url',
            'video_duration_seconds',
            'language',
            'is_featured',
            'is_breaking',
            'read_time_minutes',
            'view_count',
            'like_count',
            'dislike_count',
            'comment_count',
            'published_at',
            'source_name',
            'state',
            'district',
            'is_regional',
            'priority_score',
            'location_tags',
            'metadata',
            'category__id',
            'category__name',
            'category__slug',
            'category__name_translations',
            'category__icon_url',
            'category__color_hex',
            'category__sort_order',
        )
        .annotate(
            freshness_priority=Case(
                When(published_at__date=today, then=Value(1)),
                When(published_at__date=yesterday, then=Value(2)),
                default=Value(3),
                output_field=IntegerField(),
            )
        )
        .order_by('freshness_priority', '-published_at')[:limit]
    )


def get_published_blogs(limit: int = 20):
    return (
        Blog.objects
        .filter(is_published=True)
        .select_related('author', 'category')
        .order_by('-published_at')[:limit]
    )


def get_active_live_news(language: str = 'all'):
    queryset = LiveNews.objects.filter(is_active=True)
    if language and language != 'all':
        queryset = queryset.filter(language=language)
    return queryset.order_by('sort_order', '-created_at')


def get_recent_epapers(language: str = 'en', limit: int = 10):
    return (
        EPaper.objects
        .filter(is_active=True, language=language)
        .order_by('-edition_date')[:limit]
    )


def get_articles_due_for_publishing():
    return Article.objects.filter(
        status=Article.StatusChoice.SCHEDULED,
        scheduled_at__lte=timezone.now(),
    )

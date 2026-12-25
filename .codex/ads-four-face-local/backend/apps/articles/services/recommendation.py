from __future__ import annotations
from typing import List, Dict
from django.core.cache import cache
from django.utils import timezone
from datetime import timedelta
from datetime import date
from django.db.models import Count
import math
import logging
import json

from django.conf import settings

from apps.articles.models import Article, ReadingHistory
from apps.bookmarks.models import Bookmark
from apps.core.utils.logging import structured_log
from apps.analytics.personalization import AIPersonalizationRankingService
from apps.analytics.trends import TrendDetectionService

logger = logging.getLogger(__name__)


RECOMMENDATION_CACHE_TTL = 60 * 5  # 5 minutes


def _get_weight_config(ab_variant: str | None = None) -> Dict[str, float]:
    """Resolve weight configuration for A/B testing.

    Priority order:
      1. Redis key `recommendation_weights:{variant}` (JSON)
      2. Redis key `recommendation_weights` (JSON)
      3. Django setting `RECOMMENDATION_WEIGHTS`
      4. Defaults
    """
    default = getattr(settings, 'RECOMMENDATION_WEIGHTS', None) or {
        'preferred': 5.0,
        'bookmarked': 3.0,
        'recent': 2.0,
        'trending': 1.0,
        'category_strength_multiplier': 1.0,
    }

    try:
        if ab_variant:
            key = f'recommendation_weights:{ab_variant}'
            raw = cache.get(key)
            if raw:
                return json.loads(raw) if isinstance(raw, str) else raw
        raw = cache.get('recommendation_weights')
        if raw:
            return json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        logger.exception('Failed reading recommendation weights from cache')

    return default


def _get_trending_article_ids(limit: int = 200) -> set:
    qs = Article.objects.filter(status=Article.StatusChoice.PUBLISHED).order_by('-view_count')[:limit]
    return set(qs.values_list('id', flat=True))


def _compute_category_strengths(user, lookback_days: int = 90, decay_half_life_days: float = 7.0) -> Dict[int, float]:
    """Compute per-category strength from reading history using exponential time decay.

    More recent reads contribute much more; older reads decay exponentially.
    Returns mapping: category_id -> strength (float)
    """
    since = timezone.now() - timedelta(days=lookback_days)
    qs = ReadingHistory.objects.filter(user=user, created_at__gte=since).select_related('article__category')
    strengths: Dict[int, float] = {}
    for ev in qs.iterator():
        cid = ev.article.category_id
        age_days = (timezone.now() - ev.created_at).total_seconds() / 86400.0
        # decay factor: exp(-ln(2) * age / half_life)
        decay = math.exp(-math.log(2) * (age_days / max(0.1, decay_half_life_days)))
        strengths[cid] = strengths.get(cid, 0.0) + decay
    return strengths


def _user_bookmarked_categories(user) -> List[int]:
    qs = (
        Bookmark.objects.filter(user=user)
        .select_related('article__category')
        .values_list('article__category', flat=True)
        .distinct()
    )
    return list(qs)


def _user_recently_viewed_categories(user, days: int = 7) -> List[int]:
    since = timezone.now() - timedelta(days=days)
    qs = (
        ReadingHistory.objects.filter(user=user, created_at__gte=since)
        .select_related('article__category')
        .order_by('-created_at')
        .values_list('article__category', flat=True)
    )
    # keep order and unique
    seen = set()
    res = []
    for cid in qs:
        if cid and cid not in seen:
            seen.add(cid)
            res.append(cid)
    return res


def _user_location(user) -> dict:
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    try:
        from apps.accounts.location_profile_service import user_location_text
        location = user_location_text(user)
        if location:
            return location
    except Exception:
        pass
    return {
        'village': (getattr(user, 'location_village', '') or '').strip(),
        'subdistrict': (getattr(user, 'location_subdistrict', '') or '').strip(),
        'district': (getattr(user, 'location_district', '') or getattr(user, 'location_city', '') or '').strip(),
        'state': (getattr(user, 'location_state', '') or '').strip(),
    }


def _same(left, right) -> bool:
    return (left or '').strip().lower() == (right or '').strip().lower()


def _canonical_names(location_obj) -> set[str]:
    if not location_obj:
        return set()
    values = {
        getattr(location_obj, 'name_en', None),
        getattr(location_obj, 'name_te', None),
        getattr(location_obj, 'slug', None),
        getattr(location_obj, 'code', None),
    }
    return {str(value).strip().lower() for value in values if str(value or '').strip()}


def _canonical_article_locations(article) -> dict[str, set[str]]:
    village = getattr(article, 'canonical_village', None)
    subdistrict = getattr(article, 'canonical_subdistrict', None) or getattr(village, 'subdistrict', None)
    district = getattr(article, 'canonical_district', None) or getattr(subdistrict, 'district', None)
    state = getattr(article, 'canonical_state', None) or getattr(district, 'state', None)
    return {
        'village': _canonical_names(village),
        'subdistrict': _canonical_names(subdistrict),
        'district': _canonical_names(district),
        'state': _canonical_names(state),
    }


def _canonical_match(article, level: str, value: str) -> bool:
    normalized = (value or '').strip().lower()
    slug = normalized.replace(' ', '-')
    names = _canonical_article_locations(article).get(level, set())
    return bool(normalized and (normalized in names or slug in names))


def _article_location_score(article, location: dict) -> float:
    if not location:
        return 0.0
    tags = {str(tag).strip().lower() for tag in (getattr(article, 'location_tags', None) or []) if str(tag).strip()}
    metadata = getattr(article, 'metadata', None) or {}
    village = getattr(article, 'village', None) or metadata.get('village')
    subdistrict = getattr(article, 'subdistrict', None) or metadata.get('subdistrict')
    district = getattr(article, 'district', None)
    state = getattr(article, 'state', None)

    if location.get('village') and (_canonical_match(article, 'village', location['village']) or _same(village, location['village']) or location['village'].lower() in tags):
        return 8.0
    if location.get('subdistrict') and (_canonical_match(article, 'subdistrict', location['subdistrict']) or _same(subdistrict, location['subdistrict']) or location['subdistrict'].lower() in tags):
        return 6.5
    if location.get('district') and (_canonical_match(article, 'district', location['district']) or _same(district, location['district']) or location['district'].lower() in tags):
        return 5.0
    if location.get('state') and (_canonical_match(article, 'state', location['state']) or _same(state, location['state']) or location['state'].lower() in tags):
        return 3.0
    return 0.0


def _sort_by_location_then_freshness(articles: list, user) -> list:
    location = _user_location(user)
    return sorted(
        articles,
        key=lambda article: (
            _article_location_score(article, location),
            bool(getattr(article, 'is_featured', False)),
            getattr(article, 'view_count', 0) or 0,
            getattr(article, 'published_at', None) or timezone.datetime.min.replace(tzinfo=timezone.utc),
        ),
        reverse=True,
    )


def get_recommendations_for_user(user, limit: int = 10, ab_variant: str | None = None, max_per_category: int = 2):
    """Return top-N recommended Article objects for a user with enhancements:
      - cold-start handling
      - diversity control (max N per category)
      - time-decay on history
      - A/B weight overrides via cache
    """
    # Anonymous users -> trending
    if not user or not getattr(user, 'is_authenticated', False):
        return list(
            Article.objects.filter(status=Article.StatusChoice.PUBLISHED)
            .select_related('category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')
            .order_by('-view_count')[:limit]
        )

    cache_key = f'user_recommendations:{user.id}'
    cached = cache.get(cache_key)
    if cached:
        # cached is a list of article IDs
        try:
            ids = list(cached)
            articles_qs = Article.objects.filter(id__in=ids).select_related('category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')
            articles_map = {a.id: a for a in articles_qs}
            # preserve order
            ordered = [articles_map.get(i) for i in ids if articles_map.get(i) is not None]
            return ordered[:limit]
        except Exception:
            # fallback to full computation
            logger.exception('Failed resolving cached recommendation ids; recomputing')

    weights = _get_weight_config(ab_variant=ab_variant)

    # Compute category strengths from decayed reading history
    strengths = _compute_category_strengths(user)
    preferred_cats = set([cid for cid, s in sorted(strengths.items(), key=lambda t: t[1], reverse=True)[:5] if s > 0])
    bookmarked = set(_user_bookmarked_categories(user))
    recent = _user_recently_viewed_categories(user)
    recent_set = set(recent)
    trending_ids = _get_trending_article_ids()
    location = _user_location(user)

    # Cold-start: no signals
    has_signals = bool(strengths or bookmarked or recent)
    if not has_signals:
        # Combine trending + featured + latest
        base_qs = Article.objects.filter(status=Article.StatusChoice.PUBLISHED).select_related(
            'category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village'
        )
        trending = list(base_qs.order_by('-view_count')[:limit * 2])
        featured = list(base_qs.filter(is_featured=True).order_by('-published_at')[:limit])
        latest = list(base_qs.order_by('-published_at')[:limit])
        # Merge preserving order and uniqueness
        combined = []
        seen = set()
        for lst in (featured, trending, latest):
            for a in lst:
                if a.id not in seen:
                    combined.append(a)
                    seen.add(a.id)
                if len(combined) >= limit:
                    break
            if len(combined) >= limit:
                break
        combined = _sort_by_location_then_freshness(combined, user)[:limit]
        combined = [item.article for item in AIPersonalizationRankingService.rank_articles(combined, user=user)][:limit]
        ids = [str(a.id) for a in combined]
        cache.set(cache_key, ids, RECOMMENDATION_CACHE_TTL)
        structured_log('info', 'recommendation_cold_start', user_id=str(user.id), returned=ids)
        return combined

    # Candidate pool: recent published articles
    candidates = (
        Article.objects.filter(status=Article.StatusChoice.PUBLISHED)
        .select_related('category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')
        .order_by('-published_at')[:1000]
    )
    candidates = list(candidates)

    from apps.articles.models import RecommendationStats
    today = date.today()
    stats_by_article_id = {
        stat.article_id: stat
        for stat in RecommendationStats.objects.filter(
            date=today,
            article_id__in=[article.id for article in candidates],
        )
    }

    scored = []
    for a in candidates:
        cid = a.category_id
        score = 0.0
        # preferred (use strengths multiplier)
        if cid in preferred_cats:
            score += weights.get('preferred', 5.0) * (strengths.get(cid, 1.0) * weights.get('category_strength_multiplier', 1.0))
        # bookmarked
        if cid in bookmarked:
            score += weights.get('bookmarked', 3.0)
        # recently viewed category
        if cid in recent_set:
            score += weights.get('recent', 2.0)
        # trending
        if a.id in trending_ids:
            score += weights.get('trending', 1.0)
        location_score = _article_location_score(a, location)
        score += location_score * weights.get('location_weight', 1.0)
        # small tie-breaker: view_count normalized
        score += math.log1p(a.view_count) * 0.01
        trend_score = TrendDetectionService.trend_score_for_article(a.id, window='1h')
        score += trend_score * float(getattr(settings, 'TREND_RECOMMENDATION_WEIGHT', 0.05))

        # incorporate feedback metrics: CTR and dwell-based quality
        try:
            # read redis + today's aggregated DB counters
            imp = int(cache.get(f'rec:impr:article:{a.id}') or 0)
            clk = int(cache.get(f'rec:click:article:{a.id}') or 0)
            dwell = int(cache.get(f'rec:dwell:article:{a.id}') or 0)
            stat = stats_by_article_id.get(a.id)
            p_imp = stat.impressions if stat else 0
            p_clk = stat.clicks if stat else 0
            p_dwell = stat.dwell_seconds if stat else 0
            total_imp = imp + p_imp
            total_clk = clk + p_clk
            total_dwell = dwell + p_dwell
            ctr = (total_clk / total_imp) if total_imp > 0 else 0.0
            # quality: ratio of dwell to expected read time (seconds)
            read_time_seconds = max(1, (a.read_time_minutes or 1) * 60)
            quality_score = float(total_dwell) / float(read_time_seconds) if read_time_seconds > 0 else 0.0
        except Exception:
            ctr = 0.0
            quality_score = 0.0

        # weight by configured A/B weights
        ctr_w = weights.get('ctr_weight', 2.0)
        dwell_w = weights.get('dwell_weight', 1.0)
        score += ctr_w * ctr + dwell_w * quality_score

        # dynamic boost / penalty
        boost_ctr_thr = weights.get('boost_ctr_threshold', 0.15)
        boost_quality_thr = weights.get('boost_quality_threshold', 1.0)
        boost_mult = weights.get('boost_multiplier', 1.25)
        penalty_ctr_thr = weights.get('penalty_ctr_threshold', 0.01)
        penalty_mult = weights.get('penalty_multiplier', 0.75)
        if ctr >= boost_ctr_thr and quality_score >= boost_quality_thr:
            score *= boost_mult
        if ctr < penalty_ctr_thr:
            score *= penalty_mult

        if score > 0:
            scored.append((score, a, {
                'preferred': cid in preferred_cats,
                'bookmarked': cid in bookmarked,
                'recent': cid in recent_set,
                'trending': a.id in trending_ids,
                'location_score': location_score,
                'trend_score': trend_score,
                'strength': strengths.get(cid, 0.0),
                'ctr': ctr,
                'quality_score': quality_score,
            }))

    if not scored:
        result = list(
            Article.objects.filter(status=Article.StatusChoice.PUBLISHED)
            .select_related('category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')
            .order_by('-view_count')[:limit]
        )
        cache.set(cache_key, [str(a.id) for a in result], RECOMMENDATION_CACHE_TTL)
        return result

    # Sort by score desc
    scored.sort(key=lambda t: (t[0], t[1].view_count, t[1].published_at), reverse=True)

    # Diversity: enforce max_per_category result
    selected = []
    per_cat = {}
    for score, article, breakdown in scored:
        cid = article.category_id
        if per_cat.get(cid, 0) >= max_per_category:
            continue
        selected.append((score, article, breakdown))
        per_cat[cid] = per_cat.get(cid, 0) + 1
        if len(selected) >= limit:
            break

    base_scores = {article.id: score for score, article, _breakdown in selected}
    ai_ranked = AIPersonalizationRankingService.rank_articles(
        [article for _score, article, _breakdown in selected],
        user=user,
        base_scores=base_scores,
        explain=True,
        variant=ab_variant,
    )

    # Logging decisions for observability and admin/debug explainability.
    try:
        legacy_breakdowns = {article.id: breakdown for _score, article, breakdown in selected}
        for item in ai_ranked:
            breakdown = {**legacy_breakdowns.get(item.article.id, {}), **item.breakdown}
            structured_log('info', 'recommendation_select', user_id=str(user.id), article_id=str(item.article.id), score=item.score, breakdown=breakdown)
    except Exception:
        logger.exception('Failed logging recommendation decisions')

    articles = [item.article for item in ai_ranked[:limit]]
    cache.set(cache_key, [str(a.id) for a in articles], RECOMMENDATION_CACHE_TTL)
    return articles

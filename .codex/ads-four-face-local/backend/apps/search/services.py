"""
Search service using PostgreSQL pg_trgm + tsvector.

Two-layer search strategy:
1. tsvector full-text search for exact word matches.
2. pg_trgm similarity for fuzzy/typo-tolerant matching.

SQLite/non-PostgreSQL environments use a conservative icontains fallback so
local tests and CI can exercise the public API without changing production
PostgreSQL ranking behavior.
"""
from __future__ import annotations

import logging
import time
from hashlib import sha256
from urllib.parse import quote

from django.conf import settings
from django.contrib.postgres.search import SearchQuery, SearchRank, TrigramSimilarity
from django.core.cache import cache
from django.db import connection
from django.db.models import Case, F, FloatField, IntegerField, Q, Value, When
from django.db.models.functions import Greatest

from apps.articles.models import Article
from apps.core.utils.logging import structured_log
from .models import SearchLog

logger = logging.getLogger(__name__)

TRIGRAM_THRESHOLD = 0.2
SEARCH_RESULT_LIMIT = 20
SEARCH_CACHE_TTL = 60 * 5
UNIVERSAL_SECTION_LIMIT = 8
SEARCH_CACHE_VERSION_KEY = 'search:articles:version'


class SearchService:
    @staticmethod
    def search_articles(
        keyword: str,
        language: str = 'all',
        user=None,
        category_slug: str = None,
        log_search: bool = True,
        location: dict | None = None,
        page: int = 1,
        page_size: int = SEARCH_RESULT_LIMIT,
    ) -> tuple:
        started = time.monotonic()
        keyword = keyword.strip()[:200]

        if not keyword:
            return Article.objects.none(), 0

        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or SEARCH_RESULT_LIMIT), 100))
        location = {
            key: str((location or {}).get(key) or '').strip()
            for key in ('state', 'district', 'city', 'subdistrict', 'village')
        }
        cache_key = SearchService.make_cache_key(
            keyword,
            language,
            category_slug,
            location=location,
            page=page,
            page_size=page_size,
        )
        cached = cache.get(cache_key)
        if cached is not None:
            structured_log(
                'info',
                'search_cache_hit',
                cache_key=cache_key,
                keyword=keyword,
                language=language,
                category=category_slug or 'all',
            )
            cached_qs, result_count = SearchService._cached_queryset(cached)
            if log_search:
                SearchService._log_search_async(
                    keyword=keyword,
                    result_count=result_count,
                    language=language,
                    user_id=user.id if user and user.is_authenticated else None,
                )
            structured_log(
                'info',
                'search_executed',
                keyword=keyword,
                result_count=result_count,
                cache_hit=True,
                duration=time.monotonic() - started,
            )
            return cached_qs, result_count

        structured_log(
            'info',
            'search_cache_miss',
            cache_key=cache_key,
            keyword=keyword,
            language=language,
            category=category_slug or 'all',
        )

        qs = SearchService._base_queryset()
        if language and language != 'all':
            qs = qs.filter(language=language)
        if category_slug:
            qs = qs.filter(category__slug=category_slug)
        if any(location.values()):
            from apps.articles.selectors import article_visibility_q
            qs = qs.filter(article_visibility_q(user=user, location=location))

        if connection.vendor == 'postgresql':
            qs = SearchService._postgres_ranked_queryset(qs, keyword)
        else:
            qs = SearchService._fallback_queryset(qs, keyword)

        result_count = qs.count()
        offset = (page - 1) * page_size
        result_ids = list(qs.values_list('id', flat=True)[offset:offset + page_size])
        cache.set(
            cache_key,
            {'ids': result_ids, 'result_count': result_count},
            SearchService.cache_ttl(),
        )
        structured_log(
            'info',
            'search_cache_set',
            cache_key=cache_key,
            result_count=result_count,
            ttl=SearchService.cache_ttl(),
        )

        if log_search:
            SearchService._log_search_async(
                keyword=keyword,
                result_count=result_count,
                language=language,
                user_id=user.id if user and user.is_authenticated else None,
            )
        if log_search and result_count == 0:
            structured_log('info', 'search_zero_result', keyword=keyword, language=language, category=category_slug or 'all')
        structured_log(
            'info',
            'search_executed',
            keyword=keyword,
            result_count=result_count,
            cache_hit=False,
            duration=time.monotonic() - started,
        )
        return SearchService._cached_queryset({
            'ids': result_ids,
            'result_count': result_count,
        })

    @staticmethod
    def search_universal(
        keyword: str,
        *,
        language: str = 'en',
        user=None,
        category_slug: str | None = None,
        location: dict | None = None,
        matched_article_ids=None,
        poll_location=None,
        limit: int = UNIVERSAL_SECTION_LIMIT,
    ) -> dict:
        """Return public, typed search sections without changing article search."""
        from apps.analytics.models import TrendSnapshot
        from apps.articles.models import Blog, EPaper, LiveNews, NewsVideo
        from apps.articles.services.recommendation import get_recommendations_for_user
        from apps.categories.models import Category
        from apps.polls.models import Poll
        from apps.polls.targeting import audience_q, saved_location
        from django.utils import timezone
        from apps.posters.models import Poster, poster_public_visibility_q
        from apps.quotes.models import Quote
        from apps.ugc.selectors import get_ugc_feed_queryset

        keyword = (keyword or '').strip()[:200]
        limit = max(1, min(int(limit or UNIVERSAL_SECTION_LIMIT), 20))
        language = (language or 'en').strip().lower()
        language_q = Q() if language == 'all' else Q(language=language)
        matched_article_ids = {str(value) for value in (matched_article_ids or [])}

        ugc = get_ugc_feed_queryset(
            user=user,
            location=location,
            language=language,
        ).filter(
            Q(title__icontains=keyword)
            | Q(description__icontains=keyword)
            | Q(category__icontains=keyword)
            | Q(state__icontains=keyword)
            | Q(district__icontains=keyword)
            | Q(subdistrict__icontains=keyword)
            | Q(village__icontains=keyword)
            | SearchService._canonical_location_query(keyword)
        )[:limit]

        posters = (
            Poster.objects.filter(poster_public_visibility_q())
            .filter(language_q)
            .filter(
                Q(title__icontains=keyword)
                | Q(festival_name__icontains=keyword)
                | Q(category__icontains=keyword)
                | Q(images__caption__icontains=keyword, images__is_active=True)
            )
            .prefetch_related('images')
            .distinct()
            .order_by('sort_order', '-event_date', '-created_at')[:limit]
        )

        polls = (
            Poll.objects.filter(is_active=True)
            .filter(audience_q(poll_location if poll_location is not None else
                              saved_location(user) if user and user.is_authenticated else (None, None)))
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now()))
            .filter(
                Q(question__icontains=keyword)
                | Q(option_a__icontains=keyword)
                | Q(option_b__icontains=keyword)
                | Q(options__label__icontains=keyword)
            )
            .prefetch_related('options')
            .distinct()
            .order_by('-created_at')[:limit]
        )

        quotes = Quote.objects.filter(is_active=True).filter(
            Q(text__icontains=keyword) | Q(author__icontains=keyword)
        ).order_by('-created_at')[:limit]

        category_candidates = list(
            Category.objects.filter(is_active=True).filter(
                Q(name__icontains=keyword)
                | Q(slug__icontains=keyword)
                | Q(description__icontains=keyword)
            ).order_by('sort_order', 'name')[:limit]
        )
        if len(category_candidates) < limit:
            existing = {item.id for item in category_candidates}
            normalized = keyword.casefold()
            for category in Category.objects.filter(is_active=True).exclude(id__in=existing).order_by('sort_order', 'name'):
                translations = category.name_translations or {}
                if any(normalized in str(value).casefold() for value in translations.values()):
                    category_candidates.append(category)
                    if len(category_candidates) >= limit:
                        break

        blogs = (
            Blog.objects.filter(is_published=True, deleted_at__isnull=True)
            .filter(
                Q(title__icontains=keyword)
                | Q(content__icontains=keyword)
                | Q(seo_title__icontains=keyword)
                | Q(seo_description__icontains=keyword)
            )
            .select_related('category', 'author')
            .order_by('-published_at', '-created_at')[:limit]
        )

        epapers = (
            EPaper.objects.filter(is_active=True, deleted_at__isnull=True)
            .filter(language_q)
            .filter(Q(title__icontains=keyword) | Q(publisher_name__icontains=keyword))
            .order_by('-edition_date')[:limit]
        )

        live_news = (
            LiveNews.objects.filter(is_active=True)
            .filter(language_q)
            .filter(
                Q(title__icontains=keyword)
                | Q(description__icontains=keyword)
                | Q(channel_name__icontains=keyword)
            )
            .order_by('sort_order', '-created_at')[:limit]
        )

        videos = (
            NewsVideo.objects.filter(language_q)
            .filter(
                Q(title__icontains=keyword)
                | Q(description__icontains=keyword)
                | Q(channel_name__icontains=keyword)
                | Q(state__icontains=keyword)
                | Q(district__icontains=keyword)
                | Q(city__icontains=keyword)
                | Q(subdistrict__icontains=keyword)
                | Q(village__icontains=keyword)
            )
            .order_by('-video_priority', '-published_at', '-created_at')[:limit]
        )

        latest_trend_at = (
            TrendSnapshot.objects.filter(window=TrendSnapshot.Window.ONE_HOUR)
            .order_by('-computed_at')
            .values_list('computed_at', flat=True)
            .first()
        )
        trends = []
        if latest_trend_at:
            trends = list(
                TrendSnapshot.objects.filter(
                    window=TrendSnapshot.Window.ONE_HOUR,
                    computed_at=latest_trend_at,
                    object_label__icontains=keyword,
                ).order_by('-score')[:limit]
            )

        recommendations = []
        for article in get_recommendations_for_user(user, limit=limit * 3):
            if str(article.id) in matched_article_ids:
                continue
            if article.deleted_at is not None or article.status != Article.StatusChoice.PUBLISHED:
                continue
            if language != 'all' and article.language != language:
                continue
            if category_slug and getattr(article.category, 'slug', None) != category_slug:
                continue
            recommendations.append(article)
            if len(recommendations) >= limit:
                break

        return {
            'ugc': list(ugc),
            'posters': list(posters),
            'polls': list(polls),
            'quotes': list(quotes),
            'categories': category_candidates,
            'blogs': list(blogs),
            'epapers': list(epapers),
            'live_news': list(live_news),
            'videos': list(videos),
            'trends': trends,
            'recommendations': recommendations,
        }


    @staticmethod
    def _canonical_location_query(keyword: str) -> Q:
        keyword = (keyword or '').strip()
        if not keyword:
            return Q(pk__isnull=True)
        slug = keyword.lower().replace(' ', '-')
        paths = (
            'canonical_state',
            'canonical_district',
            'canonical_district__state',
            'canonical_subdistrict',
            'canonical_subdistrict__district',
            'canonical_subdistrict__district__state',
            'canonical_village',
            'canonical_village__subdistrict',
            'canonical_village__subdistrict__district',
            'canonical_village__subdistrict__district__state',
        )
        q = Q(pk__isnull=True)
        for path in paths:
            q |= Q(**{f'{path}__name_en__icontains': keyword})
            q |= Q(**{f'{path}__name_te__icontains': keyword})
            q |= Q(**{f'{path}__slug__icontains': slug})
        return q

    @staticmethod
    def _article_location_query(keyword: str) -> Q:
        keyword = (keyword or '').strip()
        if not keyword:
            return Q(pk__isnull=True)
        query = (
            SearchService._canonical_location_query(keyword)
            | Q(state__icontains=keyword)
            | Q(district__icontains=keyword)
            | Q(metadata__city__icontains=keyword)
            | Q(metadata__subdistrict__icontains=keyword)
            | Q(metadata__village__icontains=keyword)
        )
        if connection.vendor == 'postgresql':
            query |= Q(location_tags__contains=[keyword])
        return query

    @staticmethod
    def _base_queryset():
        return (
            Article.objects
            .filter(status=Article.StatusChoice.PUBLISHED, deleted_at__isnull=True)
            .select_related('category', 'author')
            .only(
                'id', 'title', 'slug', 'summary', 'thumbnail_url',
                'published_at', 'read_time_minutes', 'view_count',
                'source_name', 'language', 'is_featured', 'is_breaking',
                'state', 'district', 'is_regional', 'priority_score',
                'location_tags', 'metadata',
                'category__id', 'category__name', 'category__slug', 'category__name_translations',
                'category__icon_url', 'category__color_hex', 'category__sort_order',
                'author__id', 'author__full_name',
            )
        )

    @staticmethod
    def _cached_queryset(cached: dict):
        ordered_ids = cached.get('ids', [])
        result_count = int(cached.get('result_count', 0))
        if not ordered_ids:
            return Article.objects.none(), result_count
        preserved_order = Case(
            *[When(id=article_id, then=pos) for pos, article_id in enumerate(ordered_ids)],
            output_field=IntegerField(),
        )
        return (
            Article.objects
            .filter(id__in=ordered_ids)
            .select_related('category', 'author')
            .only(
                'id', 'title', 'slug', 'summary', 'thumbnail_url',
                'published_at', 'read_time_minutes', 'view_count',
                'source_name', 'language', 'is_featured', 'is_breaking',
                'state', 'district', 'is_regional', 'priority_score',
                'location_tags', 'metadata',
                'category__id', 'category__name', 'category__slug', 'category__name_translations',
                'category__icon_url', 'category__color_hex', 'category__sort_order',
                'author__id', 'author__full_name',
            )
            .order_by(preserved_order)
        ), result_count

    @staticmethod
    def _postgres_ranked_queryset(qs, keyword: str):
        search_query = SearchQuery(keyword, search_type='plain', config='simple')
        return (
            qs.annotate(
                ts_rank=SearchRank(F('search_vector'), search_query),
                title_similarity=TrigramSimilarity('title', keyword),
                summary_similarity=TrigramSimilarity('summary', keyword),
                direct_title_match=Case(
                    When(title__icontains=keyword, then=Value(1.0)),
                    default=Value(0.0),
                    output_field=FloatField(),
                ),
                combined_score=Greatest(
                    'direct_title_match', 'ts_rank', 'title_similarity', 'summary_similarity',
                    output_field=FloatField(),
                ),
            )
            .filter(
                Q(search_vector=search_query)
                | Q(title__icontains=keyword)
                | Q(summary__icontains=keyword)
                | Q(title_similarity__gte=TRIGRAM_THRESHOLD)
                | Q(summary_similarity__gte=TRIGRAM_THRESHOLD)
                | SearchService._article_location_query(keyword)
            )
            .order_by('-combined_score', '-published_at')
        )

    @staticmethod
    def _fallback_queryset(qs, keyword: str):
        structured_log('warning', 'search_postgres_fallback_used', db_vendor=connection.vendor)
        return (
            qs.filter(
                Q(title__icontains=keyword)
                | Q(summary__icontains=keyword)
                | Q(content__icontains=keyword)
                | SearchService._article_location_query(keyword)
            )
            .order_by('-is_featured', '-priority_score', '-published_at')
        )

    @staticmethod
    def make_cache_key(
        keyword: str,
        language: str = 'all',
        category_slug: str | None = None,
        *,
        location: dict | None = None,
        page: int = 1,
        page_size: int = SEARCH_RESULT_LIMIT,
    ) -> str:
        normalized_keyword = ' '.join((keyword or '').strip().lower().split())[:200]
        normalized_language = (language or 'all').strip().lower()[:20]
        normalized_category = (category_slug or 'all').strip().lower()[:80]
        location_key = ':'.join(
            str((location or {}).get(key) or 'all').strip().lower()[:100]
            for key in ('state', 'district', 'city', 'subdistrict', 'village')
        )
        version = int(cache.get(SEARCH_CACHE_VERSION_KEY, 1) or 1)
        digest = sha256(
            f'{normalized_keyword}:{normalized_language}:{normalized_category}:{location_key}:{page}:{page_size}:{version}'.encode('utf-8')
        ).hexdigest()[:24]
        readable = quote(normalized_keyword[:48] or 'empty', safe='')
        return f'search:v2:{normalized_language}:{normalized_category}:{readable}:{digest}'

    @staticmethod
    def invalidate_article_cache() -> None:
        try:
            cache.incr(SEARCH_CACHE_VERSION_KEY)
        except (ValueError, TypeError, NotImplementedError):
            cache.set(SEARCH_CACHE_VERSION_KEY, 2, timeout=None)

    @staticmethod
    def cache_ttl() -> int:
        return max(1, int(getattr(settings, 'SEARCH_CACHE_TTL_SECONDS', SEARCH_CACHE_TTL)))

    @staticmethod
    def _log_search_async(keyword: str, result_count: int, language: str, user_id=None):
        from .tasks import log_search_query
        try:
            log_search_query.delay(
                keyword=keyword,
                result_count=result_count,
                language=language,
                user_id=str(user_id) if user_id else None,
            )
        except Exception:
            logger.warning('Could not enqueue search log task for keyword: %s', keyword)
            structured_log('warning', 'search_log_enqueue_failed', keyword=keyword)

    @staticmethod
    def get_trending_keywords(days: int = 7, limit: int = 20) -> list:
        from datetime import timedelta
        from django.db.models import Count
        from django.utils import timezone

        started = time.monotonic()
        since = timezone.now() - timedelta(days=days)
        results = (
            SearchLog.objects
            .filter(created_at__gte=since, result_count__gt=0)
            .values('keyword')
            .annotate(search_count=Count('id'))
            .order_by('-search_count')[:limit]
        )
        structured_log('info', 'search_trending_generated', days=days, limit=limit, duration=time.monotonic() - started)
        return results

    @staticmethod
    def get_zero_result_keywords(days: int = 7, limit: int = 20) -> list:
        from datetime import timedelta
        from django.db.models import Count
        from django.utils import timezone

        started = time.monotonic()
        since = timezone.now() - timedelta(days=days)
        results = (
            SearchLog.objects
            .filter(created_at__gte=since, result_count=0)
            .values('keyword')
            .annotate(search_count=Count('id'))
            .order_by('-search_count')[:limit]
        )
        structured_log('info', 'search_zero_results_generated', days=days, limit=limit, duration=time.monotonic() - started)
        return results

    @staticmethod
    def get_suggestions(keyword: str, *, language: str = 'en', limit: int = 8) -> list[str]:
        normalized = ' '.join((keyword or '').strip().lower().split())
        if not normalized:
            return []
        candidates = []
        try:
            trending = SearchService.get_trending_keywords(days=14, limit=50)
            for row in trending:
                term = str(row.get('keyword') or '').strip()
                term_lower = term.lower()
                if term and term_lower != normalized and (normalized in term_lower or term_lower in normalized):
                    candidates.append(term)
        except Exception:
            logger.exception('search_suggestions_trending_failed')

        tokens = [token for token in normalized.split() if len(token) >= 2]
        for token in tokens:
            if token != normalized:
                candidates.append(token)

        seen = set()
        suggestions = []
        for item in candidates:
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            suggestions.append(item)
            if len(suggestions) >= limit:
                break
        return suggestions

from __future__ import annotations

import time

from django.conf import settings
from django.db.models import Q

from apps.articles.selectors import get_active_live_news, get_feed_queryset
from apps.core.utils.logging import structured_log
from apps.feed.cache import get_cached_feed, make_cache_key, set_cached_feed
from apps.feed.services.adapters import ArticleAdapter, LiveNewsAdapter, UGCAdapter
from apps.feed.services.ranking import UnifiedRankingService
from apps.ugc.selectors import get_ugc_feed_queryset


def _user_location_text(user) -> dict[str, str]:
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    try:
        from apps.accounts.location_profile_service import user_location_text
        return user_location_text(user)
    except Exception:
        return {}


class UnifiedFeedService:
    VALID_INCLUDES = {'all', 'articles', 'ugc', 'live'}

    def get_feed(
        self,
        *,
        user=None,
        include: str = 'all',
        language: str = 'en',
        state: str | None = None,
        district: str | None = None,
        city: str | None = None,
        village: str | None = None,
        subdistrict: str | None = None,
        category: str | None = None,
        limit_per_source: int | None = None,
        scope: str = 'main',
    ) -> list[dict]:
        started = time.monotonic()
        include = include if include in self.VALID_INCLUDES else 'all'
        scope = scope if scope in {'main', 'local'} else 'main'
        limits = self._limits(limit_per_source)
        cache_key = self._cache_key(
            user=user,
            include=include,
            language=language,
            scope=scope,
            state=state,
            district=district,
            city=city,
            village=village,
            subdistrict=subdistrict,
            category=category,
            limits=limits,
        )
        cached = get_cached_feed(cache_key)
        if cached is not None:
            return cached

        items: list[dict] = []
        source_counts = {'articles': 0, 'ugc': 0, 'live': 0}

        if include in {'all', 'articles'}:
            articles = get_feed_queryset(
                user=user,
                language=language,
                category_slug=category,
                state=state,
                district=district,
                city=city,
                village=village,
                subdistrict=subdistrict,
                scope=scope,
            )[:limits['articles']]
            adapted = ArticleAdapter.adapt_many(articles)
            source_counts['articles'] = len(adapted)
            items.extend(adapted)

        if include in {'all', 'ugc'}:
            ugc_items = get_ugc_feed_queryset(
                user=user,
                location={
                    'state': state or '',
                    'district': district or '',
                    'city': city or '',
                    'village': village or '',
                    'subdistrict': subdistrict or '',
                },
                scope=scope,
                language=language,
            )
            if category:
                ugc_items = self._filter_ugc_category(ugc_items, category)
            ugc_items = ugc_items[:limits['ugc']]
            adapted = UGCAdapter.adapt_many(ugc_items)
            source_counts['ugc'] = len(adapted)
            items.extend(adapted)

        if include in {'all', 'live'} and not category:
            live_items = get_active_live_news(language)[:limits['live']]
            adapted = LiveNewsAdapter.adapt_many(live_items)
            source_counts['live'] = len(adapted)
            items.extend(adapted)

        aggregation_duration = time.monotonic() - started
        structured_log(
            'info',
            'unified_feed_aggregated',
            include=include,
            source_counts=source_counts,
            total_items=len(items),
            duration=aggregation_duration,
        )
        ranking_started = time.monotonic()
        ranked = UnifiedRankingService.rank(
            items,
            user=user,
            location={
                'state': state or '',
                'district': district or '',
                'city': city or '',
                'village': village or '',
                'subdistrict': subdistrict or '',
            },
            scope=scope,
        )
        ranking_duration = time.monotonic() - ranking_started
        structured_log(
            'info',
            'unified_feed_ranked',
            include=include,
            total_items=len(ranked),
            duration=ranking_duration,
        )
        set_cached_feed(cache_key, ranked)
        return ranked

    @staticmethod
    def _filter_ugc_category(queryset, category: str):
        from apps.categories.models import Category

        requested = (category or '').strip()
        if not requested:
            return queryset
        configured = Category.objects.filter(slug__iexact=requested).only('slug', 'name').first()
        category_q = Q(category__iexact=requested)
        if configured:
            category_q |= Q(category__iexact=configured.slug) | Q(category__iexact=configured.name)
        return queryset.filter(category_q)

    @staticmethod
    def _limits(limit_per_source: int | None = None) -> dict[str, int]:
        if limit_per_source is not None:
            value = max(1, int(limit_per_source))
            return {'articles': value, 'ugc': value, 'live': value}
        return {
            'articles': max(1, int(getattr(settings, 'FEED_ARTICLE_LIMIT', 50))),
            'ugc': max(1, int(getattr(settings, 'FEED_UGC_LIMIT', 50))),
            'live': max(1, int(getattr(settings, 'FEED_LIVE_LIMIT', 10))),
        }

    @staticmethod
    def _cache_key(
        *,
        user,
        include: str,
        language: str,
        state: str | None,
        district: str | None,
        city: str | None,
        village: str | None,
        subdistrict: str | None,
        category: str | None,
        scope: str,
        limits: dict,
    ) -> str:
        user_id = str(getattr(user, 'id', 'anonymous')) if getattr(user, 'is_authenticated', False) else 'anonymous'
        location = _user_location_text(user)
        return make_cache_key(
            user_id=user_id,
            include=include,
            language=language,
            scope=scope,
            state=state or '',
            district=district or '',
            city=city or '',
            village=village or '',
            subdistrict=subdistrict or '',
            category=category or '',
            limits=limits,
            location=location,
        )

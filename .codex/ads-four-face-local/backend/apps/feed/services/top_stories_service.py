"""Editorial highlights followed by a bounded, freshness-weighted news ranking."""
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from apps.analytics.models import AnalyticsEvent
from apps.articles.models import Article
from apps.articles.selectors import article_visibility_q
from apps.feed.services.most_viewed_service import MostViewedContentService
from apps.feed.top_stories_cache import VERSION_KEY
from apps.ugc.services.feed_adapter_service import UGCFeedAdapterService


class TopStoriesService:
    CACHE_TTL = 60
    CANDIDATES_PER_SOURCE = 200

    def get_items(self, *, user=None, language='all', limit=10, location=None):
        location = {key: str((location or {}).get(key) or '').strip()
                    for key in ('state', 'district', 'city', 'subdistrict', 'village')}
        now = timezone.now()
        sources = self._sources(language, location)
        # Read pins live so expiry and editorial removal do not wait for cache TTL.
        pins = []
        for kind, queryset in sources:
            rows = queryset.select_related(None).prefetch_related(None).only(
                'id', 'published_at', 'top_story_priority',
            ).filter(is_top_story=True).filter(
                Q(top_story_expires_at__isnull=True) | Q(top_story_expires_at__gt=now),
            ).order_by('-top_story_priority', '-published_at', '-id')[:limit]
            pins.extend(self._row(kind, obj, pinned=True) for obj in rows)
        pins.sort(key=lambda row: (row['priority'], row['published_at'], row['id']), reverse=True)
        pins = pins[:limit]

        key = 'top-stories:' + MostViewedContentService._cache_key(language, '24h', limit, location)
        key += ':' + str(cache.get(VERSION_KEY, 'initial'))
        fallback = cache.get(key)
        if fallback is None:
            fallback = self._fallback(sources, now)
            cache.set(key, fallback, self.CACHE_TTL)
        pinned_ids = {(row['type'], row['id']) for row in pins}
        ranking = pins + [row for row in fallback if (row['type'], row['id']) not in pinned_ids]
        eligible = set()
        for kind, queryset in sources:
            ids = [row['id'] for row in ranking if row['type'] == kind]
            eligible.update((kind, str(pk)) for pk in queryset.filter(pk__in=ids).values_list('pk', flat=True))
        ranking = [row for row in ranking if (row['type'], row['id']) in eligible]
        # Reuse existing hydration, including visibility/status checks and per-user UGC state.
        items = MostViewedContentService()._hydrate(
            ranking[:limit + 20], user=user, language=language, location=location,
        )[:limit]
        details = {(row['type'], row['id']): row for row in ranking}
        for item in items:
            row = details[(item['type'], item['id'])]
            item.pop('period_view_count', None)
            item['metadata'].update({
                'is_top_story': row['pinned'],
                'top_story_reason': 'editorial' if row['pinned'] else 'popular_recent',
                'top_story_score': row['score'],
            })
        return items

    @staticmethod
    def _sources(language, location):
        articles = Article.objects.filter(
            status=Article.StatusChoice.PUBLISHED, deleted_at__isnull=True,
            published_at__isnull=False, published_at__lte=timezone.now(),
        ).filter(article_visibility_q(user=None, location=location))
        if language and language != 'all':
            articles = articles.filter(language=language)
        ugc = UGCFeedAdapterService.get_approved_ugc_queryset(
            user=None, location=location, scope='main', language=language,
        ).filter(published_at__isnull=False, published_at__lte=timezone.now())
        return [('article', articles), ('ugc', ugc)]

    @staticmethod
    def _row(kind, obj, *, pinned=False, score=0):
        return {
            'type': kind, 'id': str(obj.pk), 'published_at': obj.published_at,
            'priority': obj.top_story_priority, 'pinned': pinned,
            'score': round(score, 4), 'period_view_count': 0,
        }

    def _fallback(self, sources, now):
        ranking = []
        for kind, queryset in sources:
            candidates = list(queryset.select_related(None).prefetch_related(None)
                              .only('id', 'published_at', 'top_story_priority')
                              .filter(published_at__gte=now - timedelta(days=7))
                              .order_by('-published_at', '-id')[:self.CANDIDATES_PER_SOURCE])
            field = 'article' if kind == 'article' else 'submission'
            events = AnalyticsEvent.objects.filter(
                **{f'{field}_id__in': [obj.pk for obj in candidates]},
                occurred_at__gte=now - timedelta(hours=24), occurred_at__lte=now,
            ).order_by().values(f'{field}_id').annotate(
                users=Count('user_id', distinct=True, filter=Q(event_type='article_open')),
                guests=Count('guest_hash', distinct=True, filter=(
                    Q(event_type='article_open', user_id__isnull=True) & ~Q(guest_hash='')
                )),
                shares=Count('id', filter=Q(event_type='share')),
            )
            metrics = {row[f'{field}_id']: row for row in events}
            for obj in candidates:
                counts = metrics.get(obj.pk, {})
                readers = counts.get('users', 0) + counts.get('guests', 0)
                age_hours = max(0, (now - obj.published_at).total_seconds() / 3600)
                score = (1 + 5 * readers + 8 * min(counts.get('shares', 0), 25)) / (1 + age_hours / 6)
                ranking.append(self._row(kind, obj, score=score))
        ranking.sort(key=lambda row: (row['score'], row['published_at'], row['id']), reverse=True)
        return ranking

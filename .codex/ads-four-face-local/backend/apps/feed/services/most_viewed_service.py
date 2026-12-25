import hashlib
import json
from datetime import datetime, timedelta, timezone as datetime_timezone

from django.core.cache import cache
from django.db.models import Count, F, Prefetch, Q
from django.utils import timezone

from apps.analytics.models import AnalyticsEvent
from apps.articles.models import Article, ArticleMedia
from apps.articles.selectors import article_visibility_q
from apps.feed.services.adapters import ArticleAdapter, UGCAdapter
from apps.ugc.models import UserNewsSubmission
from apps.ugc.services.feed_adapter_service import UGCFeedAdapterService


class MostViewedContentService:
    CACHE_TTL = 300
    PERIODS = {
        '24h': timedelta(hours=24),
        '7d': timedelta(days=7),
    }

    def get_items(self, *, user=None, language='all', period='24h', limit=10, location=None):
        location = {
            key: str((location or {}).get(key) or '').strip()
            for key in ('state', 'district', 'city', 'subdistrict', 'village')
        }
        cache_key = self._cache_key(language, period, limit, location)
        ranking = cache.get(cache_key)
        if ranking is None:
            ranking = self._build_ranking(
                language=language,
                period=period,
                limit=limit,
                location=location,
            )
            cache.set(cache_key, ranking, self.CACHE_TTL)
        return self._hydrate(ranking, user=user, language=language, location=location)

    def _build_ranking(self, *, language, period, limit, location):
        since = timezone.now() - self.PERIODS[period]
        articles = self._article_ranking(language, since, limit, location)
        submissions = self._ugc_ranking(language, since, limit, location)
        ranking = articles + submissions
        ranking.sort(
            key=lambda row: (row['period_view_count'], row['published_at'], row['id']),
            reverse=True,
        )
        for row in ranking:
            row.pop('published_at', None)
        return ranking[:limit]

    @staticmethod
    def _unique_view_annotations(prefix, since):
        event_filter = Q(
            **{
                f'{prefix}__event_type': AnalyticsEvent.EventType.ARTICLE_OPEN,
                f'{prefix}__occurred_at__gte': since,
            }
        )
        return {
            'authenticated_viewers': Count(
                f'{prefix}__user_id',
                filter=event_filter & Q(**{f'{prefix}__user_id__isnull': False}),
                distinct=True,
            ),
            'guest_viewers': Count(
                f'{prefix}__guest_hash',
                filter=(
                    event_filter
                    & Q(**{f'{prefix}__user_id__isnull': True})
                    & ~Q(**{f'{prefix}__guest_hash': ''})
                ),
                distinct=True,
            ),
        }

    def _article_ranking(self, language, since, limit, location):
        queryset = (
            Article.objects.filter(
                status=Article.StatusChoice.PUBLISHED,
                deleted_at__isnull=True,
                published_at__isnull=False,
            )
            .filter(article_visibility_q(user=None, location=location))
        )
        if language and language != 'all':
            queryset = queryset.filter(language=language)
        rows = self._ranked_rows(
            queryset,
            relation='analytics_events',
            published_field='published_at',
            limit=limit,
            since=since,
        )
        return [{'type': 'article', **row} for row in rows]

    def _ugc_ranking(self, language, since, limit, location):
        queryset = UGCFeedAdapterService.get_approved_ugc_queryset(
            user=None,
            location=location,
            scope='main',
            language=language,
        )
        rows = self._ranked_rows(
            queryset,
            relation='analytics_events',
            published_field='published_at',
            limit=limit,
            since=since,
        )
        return [{'type': 'ugc', **row} for row in rows]

    def _ranked_rows(self, queryset, *, relation, published_field, limit, since):
        annotations = self._unique_view_annotations(relation, since)
        rows = (
            queryset.annotate(**annotations)
            .annotate(
                period_view_count=F('authenticated_viewers') + F('guest_viewers'),
            )
            .filter(Q(authenticated_viewers__gt=0) | Q(guest_viewers__gt=0))
            .order_by('-period_view_count', f'-{published_field}', '-id')
            .values('id', published_field, 'period_view_count')[:limit]
        )
        return [
            {
                'id': str(row['id']),
                'period_view_count': int(row['period_view_count']),
                'published_at': row[published_field] or datetime.min.replace(tzinfo=datetime_timezone.utc),
            }
            for row in rows
        ]

    def _hydrate(self, ranking, *, user, language, location):
        if not ranking:
            return []
        article_ids = [row['id'] for row in ranking if row['type'] == 'article']
        ugc_ids = [row['id'] for row in ranking if row['type'] == 'ugc']

        articles = (
            Article.objects.filter(
                id__in=article_ids,
                status=Article.StatusChoice.PUBLISHED,
                deleted_at__isnull=True,
                published_at__isnull=False,
            )
            .filter(article_visibility_q(user=None, location=location))
            .select_related('category', 'author')
            .prefetch_related(Prefetch('media_items', queryset=ArticleMedia.objects.order_by('sort_order', 'created_at', 'id')))
        )
        if language and language != 'all':
            articles = articles.filter(language=language)
        article_map = {str(article.id): article for article in articles}

        submissions = UGCFeedAdapterService.get_approved_ugc_queryset(
            user=user,
            location=location,
            scope='main',
            language=language,
        ).filter(id__in=ugc_ids)
        ugc_map = {str(submission.id): submission for submission in submissions}

        items = []
        for row in ranking:
            content = article_map.get(row['id']) if row['type'] == 'article' else ugc_map.get(row['id'])
            if content is None:
                continue
            item = ArticleAdapter.adapt(content) if row['type'] == 'article' else UGCAdapter.adapt(content)
            item['view_count'] = int(getattr(content, 'view_count', 0) or 0)
            item['period_view_count'] = row['period_view_count']
            items.append(item)
        return items

    @staticmethod
    def _cache_key(language, period, limit, location):
        payload = json.dumps(
            {'language': language, 'period': period, 'limit': limit, 'location': location},
            sort_keys=True,
            separators=(',', ':'),
        )
        return f'feed:most-viewed:v1:{hashlib.sha256(payload.encode("utf-8")).hexdigest()}'

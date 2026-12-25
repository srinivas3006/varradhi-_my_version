from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.analytics.models import AnalyticsEvent, TrendSnapshot
from apps.core.utils.logging import structured_log


TREND_WINDOW_SECONDS = {
    '5m': 5 * 60,
    '15m': 15 * 60,
    '30m': 30 * 60,
    '1h': 60 * 60,
    '6h': 6 * 60 * 60,
    '24h': 24 * 60 * 60,
    '7d': 7 * 24 * 60 * 60,
}
TREND_CACHE_TTL = 60 * 10
TREND_CACHE_KEY = 'trends:{trend_type}:{window}'
TREND_SCORE_KEY = 'trend:score:article:{article_id}:{window}'
TOKEN_RE = re.compile(r'[\w\u0C00-\u0C7F]{3,}', re.UNICODE)

DEFAULT_TREND_WEIGHTS = {
    'article_open': 5.0,
    'article_impression': 1.0,
    'read_completion': 6.0,
    'bookmark': 7.0,
    'share': 9.0,
    'reaction': 3.0,
    'recommendation_click': 4.0,
    'recommendation_impression': 0.5,
    'recommendation_dwell': 2.0,
    'notification_opened': 4.0,
    'notification_delivered': 0.25,
    'search_query': 2.0,
    'freshness': 1.5,
    'acceleration': 2.0,
    'editorial_boost': 3.0,
}


@dataclass(frozen=True)
class TrendRow:
    trend_type: str
    window: str
    object_id: str
    object_label: str
    score: float
    velocity: float
    acceleration: float
    event_count: int
    state_id: object | None = None
    district_id: object | None = None
    subdistrict_id: object | None = None
    village_id: object | None = None
    category_id: object | None = None
    metadata: dict | None = None


class TrendDetectionService:
    WINDOWS = tuple(TREND_WINDOW_SECONDS.keys())

    @classmethod
    def refresh_all(cls, *, windows: Iterable[str] | None = None, limit: int = 50) -> dict:
        started = time.monotonic()
        windows = [window for window in (windows or cls.WINDOWS) if window in TREND_WINDOW_SECONDS]
        result = {}
        for window in windows:
            result[window] = cls.refresh_window(window=window, limit=limit)
        structured_log('info', 'trend_refresh_all_complete', windows=windows, duration_ms=round((time.monotonic() - started) * 1000, 2))
        return result

    @classmethod
    def refresh_window(cls, *, window: str, limit: int = 50) -> dict:
        if window not in TREND_WINDOW_SECONDS:
            raise ValueError(f'Unsupported trend window: {window}')
        now = timezone.now()
        since = now - timedelta(seconds=TREND_WINDOW_SECONDS[window])
        previous_since = since - timedelta(seconds=TREND_WINDOW_SECONDS[window])
        current = AnalyticsEvent.objects.filter(occurred_at__gte=since, occurred_at__lte=now)
        previous = AnalyticsEvent.objects.filter(occurred_at__gte=previous_since, occurred_at__lt=since)
        rows = []
        rows.extend(cls._story_rows(current=current, previous=previous, window=window, limit=limit))
        rows.extend(cls._category_rows(current=current, previous=previous, window=window, limit=limit))
        rows.extend(cls._location_rows(current=current, previous=previous, window=window, limit=limit))
        rows.extend(cls._search_rows(current=current, previous=previous, window=window, limit=limit))
        rows.extend(cls._author_rows(current=current, previous=previous, window=window, limit=limit))
        rows.extend(cls._topic_rows(current=current, window=window, limit=limit))
        rows.extend(cls._breaking_candidates(rows=rows, window=window, limit=limit))
        cls._persist(rows, computed_at=now)
        cls._cache(rows, window=window)
        structured_log('info', 'trend_refresh_window_complete', window=window, rows=len(rows))
        return {'window': window, 'rows': len(rows)}

    @classmethod
    def trend_score_for_article(cls, article_id, *, window: str = '1h') -> float:
        key = TREND_SCORE_KEY.format(article_id=article_id, window=window)
        try:
            cached = cache.get(key)
            if cached is not None:
                return float(cached)
        except Exception:
            pass
        snapshot = (
            TrendSnapshot.objects
            .filter(window=window, trend_type__in=[TrendSnapshot.TrendType.STORY, TrendSnapshot.TrendType.BREAKING_CANDIDATE], object_id=str(article_id))
            .order_by('-computed_at', '-score')
            .first()
        )
        score = float(snapshot.score) if snapshot else 0.0
        try:
            cache.set(key, score, TREND_CACHE_TTL)
        except Exception:
            pass
        return score

    @classmethod
    def cached_trends(cls, *, trend_type: str, window: str = '1h', limit: int = 20) -> list[dict]:
        key = TREND_CACHE_KEY.format(trend_type=trend_type, window=window)
        cached = cache.get(key)
        if cached is not None:
            return cached[:limit]
        latest = (
            TrendSnapshot.objects
            .filter(trend_type=trend_type, window=window)
            .order_by('-computed_at')
            .values_list('computed_at', flat=True)
            .first()
        )
        if not latest:
            return []
        rows = [cls._snapshot_payload(item) for item in TrendSnapshot.objects.filter(trend_type=trend_type, window=window, computed_at=latest).order_by('-score')[:limit]]
        cache.set(key, rows, TREND_CACHE_TTL)
        return rows

    @classmethod
    def _story_rows(cls, *, current, previous, window: str, limit: int) -> list[TrendRow]:
        rows = current.filter(article__isnull=False).values(
            'article_id', 'article__title', 'article__author_id', 'category_id', 'state_id', 'district_id', 'subdistrict_id', 'village_id'
        ).annotate(
            event_count=Count('id'),
            impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
            opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
            completions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.READ_COMPLETION)),
            bookmarks=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.BOOKMARK)),
            shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)),
            rec_clicks=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.RECOMMENDATION_CLICK)),
            rec_impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.RECOMMENDATION_IMPRESSION)),
            notification_opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED)),
            dwell=Sum('dwell_seconds'),
        )
        previous_counts = cls._previous_counts(previous.filter(article__isnull=False), 'article_id')
        result = []
        for row in rows:
            score, velocity, acceleration = cls._score_row(row, previous_counts.get(row['article_id'], 0), window)
            result.append(TrendRow(
                trend_type=TrendSnapshot.TrendType.STORY,
                window=window,
                object_id=str(row['article_id']),
                object_label=row['article__title'] or '',
                score=score,
                velocity=velocity,
                acceleration=acceleration,
                event_count=row['event_count'],
                state_id=row['state_id'],
                district_id=row['district_id'],
                subdistrict_id=row['subdistrict_id'],
                village_id=row['village_id'],
                category_id=row['category_id'],
                metadata={'author_id': str(row['article__author_id'] or ''), 'signals': cls._signals(row)},
            ))
        return sorted(result, key=lambda item: item.score, reverse=True)[:limit]

    @classmethod
    def _category_rows(cls, *, current, previous, window: str, limit: int) -> list[TrendRow]:
        rows = current.filter(category__isnull=False).values('category_id', 'category__name').annotate(event_count=Count('id'), opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)), shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)), bookmarks=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.BOOKMARK)))
        previous_counts = cls._previous_counts(previous.filter(category__isnull=False), 'category_id')
        result = []
        for row in rows:
            score, velocity, acceleration = cls._score_row(row, previous_counts.get(row['category_id'], 0), window)
            result.append(TrendRow(TrendSnapshot.TrendType.CATEGORY, window, str(row['category_id']), row['category__name'] or '', score, velocity, acceleration, row['event_count'], category_id=row['category_id']))
        return sorted(result, key=lambda item: item.score, reverse=True)[:limit]

    @classmethod
    def _location_rows(cls, *, current, previous, window: str, limit: int) -> list[TrendRow]:
        result = []
        for level in ('state', 'district', 'subdistrict', 'village'):
            rows = current.filter(**{f'{level}__isnull': False}).values(f'{level}_id', f'{level}__name_en').annotate(event_count=Count('id'), opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)), shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)))
            previous_counts = cls._previous_counts(previous.filter(**{f'{level}__isnull': False}), f'{level}_id')
            for row in rows:
                location_id = row[f'{level}_id']
                score, velocity, acceleration = cls._score_row(row, previous_counts.get(location_id, 0), window)
                ids = {f'{level}_id': location_id}
                result.append(TrendRow(TrendSnapshot.TrendType.LOCATION, window, f'{level}:{location_id}', row[f'{level}__name_en'] or '', score, velocity, acceleration, row['event_count'], metadata={'level': level}, **ids))
        return sorted(result, key=lambda item: item.score, reverse=True)[:limit]

    @classmethod
    def _search_rows(cls, *, current, previous, window: str, limit: int) -> list[TrendRow]:
        rows = current.filter(event_type=AnalyticsEvent.EventType.SEARCH_QUERY).values('metadata__query', 'metadata__keyword').annotate(event_count=Count('id'))
        previous_counts = {}
        for row in previous.filter(event_type=AnalyticsEvent.EventType.SEARCH_QUERY).values('metadata__query', 'metadata__keyword').annotate(event_count=Count('id')):
            keyword = (row.get('metadata__query') or row.get('metadata__keyword') or '').strip().lower()
            if keyword:
                previous_counts[keyword] = row['event_count']
        result = []
        for row in rows:
            keyword = (row.get('metadata__query') or row.get('metadata__keyword') or '').strip()
            if not keyword:
                continue
            score, velocity, acceleration = cls._score_row(row, previous_counts.get(keyword.lower(), 0), window)
            result.append(TrendRow(TrendSnapshot.TrendType.SEARCH, window, keyword.lower()[:64], keyword[:250], score, velocity, acceleration, row['event_count']))
        return sorted(result, key=lambda item: item.score, reverse=True)[:limit]

    @classmethod
    def _author_rows(cls, *, current, previous, window: str, limit: int) -> list[TrendRow]:
        rows = current.filter(article__author__isnull=False).values('article__author_id', 'article__author__full_name').annotate(event_count=Count('id'), opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)), shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)))
        previous_counts = cls._previous_counts(previous.filter(article__author__isnull=False), 'article__author_id')
        result = []
        for row in rows:
            author_id = row['article__author_id']
            score, velocity, acceleration = cls._score_row(row, previous_counts.get(author_id, 0), window)
            result.append(TrendRow(TrendSnapshot.TrendType.AUTHOR, window, str(author_id), row['article__author__full_name'] or '', score, velocity, acceleration, row['event_count']))
        return sorted(result, key=lambda item: item.score, reverse=True)[:limit]

    @classmethod
    def _topic_rows(cls, *, current, window: str, limit: int) -> list[TrendRow]:
        counter = {}
        for title, summary in current.filter(article__isnull=False).values_list('article__title', 'article__summary')[:5000]:
            for token in TOKEN_RE.findall(f'{title or ""} {summary or ""}'.lower()):
                if token in {'the', 'and', 'for', 'with', 'from', 'this', 'that'}:
                    continue
                counter[token] = counter.get(token, 0) + 1
        rows = []
        seconds = TREND_WINDOW_SECONDS[window]
        for token, count in sorted(counter.items(), key=lambda item: item[1], reverse=True)[:limit]:
            velocity = count / max(seconds / 60.0, 1.0)
            rows.append(TrendRow(TrendSnapshot.TrendType.TOPIC, window, token[:64], token[:250], round(count + velocity, 4), velocity, 0.0, count))
        return rows

    @classmethod
    def _breaking_candidates(cls, *, rows: list[TrendRow], window: str, limit: int) -> list[TrendRow]:
        threshold = float(getattr(settings, 'TREND_BREAKING_SCORE_THRESHOLD', 20.0))
        candidates = []
        for row in rows:
            if row.trend_type != TrendSnapshot.TrendType.STORY:
                continue
            if row.score >= threshold or row.acceleration >= 2.0:
                candidates.append(TrendRow(TrendSnapshot.TrendType.BREAKING_CANDIDATE, window, row.object_id, row.object_label, row.score, row.velocity, row.acceleration, row.event_count, row.state_id, row.district_id, row.subdistrict_id, row.village_id, row.category_id, {**(row.metadata or {}), 'requires_editorial_review': True}))
        return sorted(candidates, key=lambda item: item.score, reverse=True)[:limit]

    @staticmethod
    def _previous_counts(qs, field: str) -> dict:
        return {row[field]: row['event_count'] for row in qs.values(field).annotate(event_count=Count('id'))}

    @classmethod
    def _score_row(cls, row: dict, previous_count: int, window: str) -> tuple[float, float, float]:
        weights = cls._weights()
        event_count = int(row.get('event_count') or 0)
        seconds = TREND_WINDOW_SECONDS[window]
        velocity = event_count / max(seconds / 60.0, 1.0)
        acceleration = (event_count + 1.0) / max(float(previous_count or 0) + 1.0, 1.0)
        score = (
            float(row.get('impressions') or 0) * weights['article_impression']
            + float(row.get('opens') or 0) * weights['article_open']
            + float(row.get('completions') or 0) * weights['read_completion']
            + float(row.get('bookmarks') or 0) * weights['bookmark']
            + float(row.get('shares') or 0) * weights['share']
            + float(row.get('rec_clicks') or 0) * weights['recommendation_click']
            + float(row.get('rec_impressions') or 0) * weights['recommendation_impression']
            + float(row.get('notification_opens') or 0) * weights['notification_opened']
            + min(float(row.get('dwell') or 0) / 60.0, 100.0)
            + velocity * weights['freshness']
            + math.log1p(acceleration) * weights['acceleration']
        )
        if not any(key in row for key in ('impressions', 'opens', 'shares', 'bookmarks')):
            score = event_count + velocity + math.log1p(acceleration) * weights['acceleration']
        return round(score, 4), round(velocity, 4), round(acceleration, 4)

    @staticmethod
    def _signals(row: dict) -> dict:
        return {key: int(row.get(key) or 0) for key in ['impressions', 'opens', 'completions', 'bookmarks', 'shares', 'rec_clicks', 'rec_impressions', 'notification_opens']}

    @staticmethod
    def _weights() -> dict:
        return {**DEFAULT_TREND_WEIGHTS, **(getattr(settings, 'TREND_DETECTION_WEIGHTS', {}) or {})}

    @classmethod
    def _persist(cls, rows: list[TrendRow], *, computed_at) -> None:
        if not rows:
            return
        TrendSnapshot.objects.bulk_create([
            TrendSnapshot(
                window=row.window,
                trend_type=row.trend_type,
                object_id=row.object_id,
                object_label=row.object_label,
                score=row.score,
                velocity=row.velocity,
                acceleration=row.acceleration,
                event_count=row.event_count,
                state_id=row.state_id,
                district_id=row.district_id,
                subdistrict_id=row.subdistrict_id,
                village_id=row.village_id,
                category_id=row.category_id,
                metadata=row.metadata or {},
                computed_at=computed_at,
            )
            for row in rows
        ], batch_size=500, ignore_conflicts=True)

    @classmethod
    def _cache(cls, rows: list[TrendRow], *, window: str) -> None:
        by_type = {}
        article_scores = {}
        for row in rows:
            by_type.setdefault(row.trend_type, []).append(cls._row_payload(row))
            if row.trend_type in {TrendSnapshot.TrendType.STORY, TrendSnapshot.TrendType.BREAKING_CANDIDATE}:
                article_scores[row.object_id] = max(article_scores.get(row.object_id, 0.0), row.score)
        for trend_type, items in by_type.items():
            cache.set(TREND_CACHE_KEY.format(trend_type=trend_type, window=window), sorted(items, key=lambda item: item['score'], reverse=True), TREND_CACHE_TTL)
        for article_id, score in article_scores.items():
            cache.set(TREND_SCORE_KEY.format(article_id=article_id, window=window), score, TREND_CACHE_TTL)

    @staticmethod
    def _row_payload(row: TrendRow) -> dict:
        return {
            'trend_type': row.trend_type,
            'window': row.window,
            'object_id': row.object_id,
            'object_label': row.object_label,
            'score': row.score,
            'velocity': row.velocity,
            'acceleration': row.acceleration,
            'event_count': row.event_count,
            'state_id': str(row.state_id or ''),
            'district_id': str(row.district_id or ''),
            'subdistrict_id': str(row.subdistrict_id or ''),
            'village_id': str(row.village_id or ''),
            'category_id': str(row.category_id or ''),
            'metadata': row.metadata or {},
        }

    @staticmethod
    def _snapshot_payload(item: TrendSnapshot) -> dict:
        return {
            'trend_type': item.trend_type,
            'window': item.window,
            'object_id': item.object_id,
            'object_label': item.object_label,
            'score': item.score,
            'velocity': item.velocity,
            'acceleration': item.acceleration,
            'event_count': item.event_count,
            'state_id': str(item.state_id or ''),
            'district_id': str(item.district_id or ''),
            'subdistrict_id': str(item.subdistrict_id or ''),
            'village_id': str(item.village_id or ''),
            'category_id': str(item.category_id or ''),
            'metadata': item.metadata or {},
        }

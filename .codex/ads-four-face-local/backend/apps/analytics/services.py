from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from typing import Any

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDay, TruncHour, TruncMonth, TruncWeek
from django.utils import timezone

from apps.accounts.location_profile_service import canonical_payload_from_ids, payload_from_user
from apps.analytics.models import AnalyticsAggregate, AnalyticsEvent
from apps.core.utils.logging import structured_log


class AnalyticsEventService:
    @classmethod
    def enqueue_event(cls, *, data: dict[str, Any], user=None) -> None:
        from .tasks import ingest_analytics_event

        payload = cls._serialize_payload(data, user=user)
        try:
            ingest_analytics_event.delay(payload)
        except Exception:
            structured_log('warning', 'analytics_event_enqueue_failed_fallback_sync', event_type=payload.get('event_type', ''))
            cls.process_event(payload)

    @classmethod
    def process_event(cls, payload):
        from django.db import transaction
        from .personalization import InterestProfileService

        event = cls.record_event(payload)
        with transaction.atomic():
            event = AnalyticsEvent.objects.select_for_update().get(pk=event.pk)
            if event.profile_processed_at is None:
                InterestProfileService.update_from_event(event)
                event.profile_processed_at = timezone.now()
                event.save(update_fields=['profile_processed_at'])
        return event

    @classmethod
    def record_event(cls, payload: dict[str, Any]) -> AnalyticsEvent:
        from apps.articles.models import Article
        from apps.categories.models import Category
        from apps.notifications.models import Notification
        from apps.ugc.models import UserNewsSubmission

        ingestion_id = payload.get('ingestion_id')
        if ingestion_id:
            existing = AnalyticsEvent.objects.filter(ingestion_id=ingestion_id).first()
            if existing:
                return existing
        article = None
        submission = None
        notification = None
        category = None
        user = None
        if payload.get('user_id'):
            from django.contrib.auth import get_user_model
            user = get_user_model().objects.filter(id=payload['user_id'], is_active=True).first()
        if payload.get('article_id'):
            article = (
                Article.objects
                .filter(id=payload['article_id'])
                .select_related(
                    'category',
                    'canonical_state',
                    'canonical_district',
                    'canonical_subdistrict',
                    'canonical_village',
                    'canonical_village__subdistrict',
                    'canonical_village__subdistrict__district',
                    'canonical_village__subdistrict__district__state',
                    'canonical_subdistrict__district',
                    'canonical_subdistrict__district__state',
                    'canonical_district__state',
                )
                .first()
            )
        if payload.get('submission_id'):
            submission = (
                UserNewsSubmission.objects
                .filter(id=payload['submission_id'])
                .select_related(
                    'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village',
                    'canonical_village__subdistrict', 'canonical_village__subdistrict__district',
                    'canonical_village__subdistrict__district__state', 'canonical_subdistrict__district',
                    'canonical_subdistrict__district__state', 'canonical_district__state',
                )
                .first()
            )
        if payload.get('notification_id'):
            notification = Notification.objects.filter(id=payload['notification_id']).first()
        if payload.get('category_id'):
            category = Category.objects.filter(id=payload['category_id'], is_active=True).first()
        elif article:
            category = article.category

        dimensions = cls._resolve_dimensions(payload=payload, user=user, content=article or submission)
        occurred_at = payload.get('occurred_at') or timezone.now()
        if isinstance(occurred_at, str):
            occurred_at = timezone.datetime.fromisoformat(occurred_at)
            if timezone.is_naive(occurred_at):
                occurred_at = timezone.make_aware(occurred_at)

        values = dict(
            event_type=payload['event_type'],
            occurred_at=occurred_at,
            user=user,
            guest_hash=cls._hash_guest(payload.get('guest_id') or payload.get('session_id') or ''),
            session_id=(payload.get('session_id') or '')[:128],
            article=article,
            submission=submission,
            notification=notification,
            category=category,
            state=dimensions.get('state'),
            district=dimensions.get('district'),
            subdistrict=dimensions.get('subdistrict'),
            village=dimensions.get('village'),
            language=(payload.get('language') or getattr(article or submission, 'language', '') or '')[:10],
            device_type=(payload.get('device_type') or '')[:30],
            dwell_seconds=int(payload.get('dwell_seconds') or 0),
            scroll_depth=int(payload.get('scroll_depth') or 0),
            metadata=payload.get('metadata') or {},
        )
        if ingestion_id:
            event, _ = AnalyticsEvent.objects.get_or_create(ingestion_id=ingestion_id, defaults=values)
        else:
            event = AnalyticsEvent.objects.create(**values)
        structured_log('info', 'analytics_event_recorded', event_type=event.event_type, event_id=str(event.id))
        return event

    @staticmethod
    def _serialize_payload(data: dict[str, Any], *, user=None) -> dict[str, Any]:
        payload = dict(data)
        for key in ['article_id', 'submission_id', 'notification_id', 'category_id', 'state_id', 'district_id', 'subdistrict_id', 'village_id']:
            if payload.get(key):
                payload[key] = str(payload[key])
        if user and getattr(user, 'is_authenticated', False):
            payload['user_id'] = str(user.id)
        client_id = payload.pop('event_id', None)
        if client_id:
            actor = ('user:' + payload['user_id']) if payload.get('user_id') else (
                'guest:' + str(payload.get('guest_id') or payload.get('session_id') or ''))
            payload['ingestion_id'] = str(uuid.uuid5(uuid.NAMESPACE_URL, f'analytics:{actor}:{client_id}'))
        else:
            payload['ingestion_id'] = str(uuid.uuid4())
        payload['occurred_at'] = timezone.now().isoformat()
        return payload

    @classmethod
    def _resolve_dimensions(cls, *, payload: dict[str, Any], user=None, content=None) -> dict:
        explicit = {key: payload.get(key) for key in ['state_id', 'district_id', 'subdistrict_id', 'village_id'] if payload.get(key)}
        if explicit:
            try:
                resolved = canonical_payload_from_ids(explicit)
                return {'state': resolved.state, 'district': resolved.district, 'subdistrict': resolved.subdistrict, 'village': resolved.village}
            except Exception:
                pass
        if content:
            return cls._content_dimensions(content)
        if user and getattr(user, 'is_authenticated', False):
            try:
                resolved = payload_from_user(user)
                return {'state': resolved.state, 'district': resolved.district, 'subdistrict': resolved.subdistrict, 'village': resolved.village}
            except Exception:
                pass
        return {'state': None, 'district': None, 'subdistrict': None, 'village': None}

    @staticmethod
    def _content_dimensions(content) -> dict:
        village = getattr(content, 'canonical_village', None)
        subdistrict = getattr(content, 'canonical_subdistrict', None)
        district = getattr(content, 'canonical_district', None)
        state = getattr(content, 'canonical_state', None)
        if village:
            subdistrict = village.subdistrict
            district = subdistrict.district
            state = district.state
        elif subdistrict:
            district = subdistrict.district
            state = district.state
        elif district:
            state = district.state
        return {'state': state, 'district': district, 'subdistrict': subdistrict, 'village': village}

    @staticmethod
    def _hash_guest(value: str) -> str:
        value = (value or '').strip()
        if not value:
            return ''
        return hashlib.sha256(value.encode('utf-8')).hexdigest()


class AnalyticsAggregationService:
    PERIOD_TRUNC = {
        AnalyticsAggregate.PeriodType.HOUR: TruncHour,
        AnalyticsAggregate.PeriodType.DAY: TruncDay,
        AnalyticsAggregate.PeriodType.WEEK: TruncWeek,
        AnalyticsAggregate.PeriodType.MONTH: TruncMonth,
    }

    @classmethod
    def aggregate(cls, *, period_type: str = AnalyticsAggregate.PeriodType.DAY, since=None) -> int:
        period_type = period_type if period_type in AnalyticsAggregate.PeriodType.values else AnalyticsAggregate.PeriodType.DAY
        since = since or (timezone.now() - timedelta(days=1))
        trunc = cls.PERIOD_TRUNC[period_type]
        rows = (
            AnalyticsEvent.objects
            .filter(occurred_at__gte=since)
            .annotate(period=trunc('occurred_at'))
            .values('period', 'event_type', 'state_id', 'district_id', 'subdistrict_id', 'village_id', 'category_id', 'language')
            .annotate(
                event_count=Count('id'),
                unique_users=Count('user_id', filter=Q(user_id__isnull=False), distinct=True),
                unique_guests=Count('guest_hash', filter=~Q(guest_hash=''), distinct=True),
                total_dwell_seconds=Sum('dwell_seconds'),
                total_scroll_depth=Sum('scroll_depth'),
            )
            .order_by()
        )
        updated = 0
        for row in rows:
            AnalyticsAggregate.objects.update_or_create(
                period_type=period_type,
                period_start=row['period'],
                event_type=row['event_type'],
                state_id=row['state_id'],
                district_id=row['district_id'],
                subdistrict_id=row['subdistrict_id'],
                village_id=row['village_id'],
                category_id=row['category_id'],
                language=row['language'] or '',
                defaults={
                    'event_count': row['event_count'] or 0,
                    'unique_users': row['unique_users'] or 0,
                    'unique_guests': row['unique_guests'] or 0,
                    'total_dwell_seconds': row['total_dwell_seconds'] or 0,
                    'total_scroll_depth': row['total_scroll_depth'] or 0,
                },
            )
            updated += 1
        structured_log('info', 'analytics_aggregation_complete', period_type=period_type, rows=updated)
        return updated


class EditorialAnalyticsService:
    @staticmethod
    def _since(days: int):
        return timezone.now() - timedelta(days=max(1, min(int(days or 7), 90)))

    @classmethod
    def overview(cls, *, days: int = 7) -> dict:
        since = cls._since(days)
        qs = AnalyticsEvent.objects.filter(occurred_at__gte=since)
        totals = qs.aggregate(
            total_events=Count('id'),
            article_opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
            article_impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
            feed_refreshes=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.FEED_REFRESH)),
            search_queries=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SEARCH_QUERY)),
            notification_opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED)),
            notification_delivered=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_DELIVERED)),
            avg_scroll_depth=Avg('scroll_depth'),
            total_dwell_seconds=Sum('dwell_seconds'),
        )
        return {
            'period_days': days,
            'total_events': totals['total_events'] or 0,
            'article_opens': totals['article_opens'] or 0,
            'article_impressions': totals['article_impressions'] or 0,
            'feed_refreshes': totals['feed_refreshes'] or 0,
            'search_queries': totals['search_queries'] or 0,
            'notification_opens': totals['notification_opens'] or 0,
            'notification_delivered': totals['notification_delivered'] or 0,
            'avg_scroll_depth': round(float(totals['avg_scroll_depth'] or 0), 2),
            'total_dwell_seconds': totals['total_dwell_seconds'] or 0,
        }

    @classmethod
    def top_dimension(cls, *, dimension: str, days: int = 7, limit: int = 20) -> list[dict]:
        since = cls._since(days)
        allowed = {'state', 'district', 'subdistrict', 'village', 'category'}
        if dimension not in allowed:
            dimension = 'district'
        name_field = f'{dimension}__name_en' if dimension != 'category' else 'category__name'
        rows = (
            AnalyticsEvent.objects
            .filter(occurred_at__gte=since, **{f'{dimension}__isnull': False})
            .values(f'{dimension}_id', name_field)
            .annotate(
                event_count=Count('id'),
                article_opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
                article_impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
                shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)),
                bookmarks=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.BOOKMARK)),
            )
            .order_by('-event_count')[:limit]
        )
        return [
            {
                'id': str(row[f'{dimension}_id']),
                'name': row[name_field] or '',
                'event_count': row['event_count'],
                'article_opens': row['article_opens'],
                'article_impressions': row['article_impressions'],
                'shares': row['shares'],
                'bookmarks': row['bookmarks'],
            }
            for row in rows
        ]

    @classmethod
    def trending_stories(cls, *, days: int = 2, limit: int = 20, **filters) -> list[dict]:
        since = cls._since(days)
        qs = AnalyticsEvent.objects.filter(occurred_at__gte=since, article__isnull=False)
        for key in ['state_id', 'district_id', 'subdistrict_id', 'village_id', 'category_id']:
            if filters.get(key):
                qs = qs.filter(**{key: filters[key]})
        rows = (
            qs.values('article_id', 'article__title', 'article__slug')
            .annotate(
                opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
                impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
                shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)),
                notification_opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED)),
                dwell=Sum('dwell_seconds'),
            )
            .order_by('-opens', '-shares', '-impressions')[:limit]
        )
        results = []
        for row in rows:
            score = (row['opens'] * 5) + (row['shares'] * 8) + (row['notification_opens'] * 4) + (row['impressions'] * 1) + min(int(row['dwell'] or 0) / 60.0, 100)
            results.append({
                'id': str(row['article_id']),
                'name': row['article__title'] or row['article__slug'] or '',
                'event_count': row['opens'] + row['impressions'] + row['shares'] + row['notification_opens'],
                'article_opens': row['opens'],
                'article_impressions': row['impressions'],
                'shares': row['shares'],
                'score': round(score, 2),
            })
        return sorted(results, key=lambda item: item['score'], reverse=True)


class ContentPerformanceService:
    ENGAGEMENT_EVENTS = {
        AnalyticsEvent.EventType.BOOKMARK,
        AnalyticsEvent.EventType.SHARE,
        AnalyticsEvent.EventType.REACTION,
        AnalyticsEvent.EventType.READ_COMPLETION,
        AnalyticsEvent.EventType.VIDEO_COMPLETE,
    }

    @staticmethod
    def _days(value: int) -> int:
        return max(1, min(int(value or 7), 90))

    @staticmethod
    def _reach(qs) -> dict:
        values = qs.aggregate(
            authenticated=Count('user_id', filter=Q(user_id__isnull=False), distinct=True),
            guests=Count('guest_hash', filter=~Q(guest_hash=''), distinct=True),
        )
        authenticated = values['authenticated'] or 0
        guests = values['guests'] or 0
        return {'total': authenticated + guests, 'authenticated': authenticated, 'guests': guests}

    @classmethod
    def _metrics(cls, qs) -> dict:
        totals = qs.aggregate(
            impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
            opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
            read_completions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.READ_COMPLETION)),
            shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)),
            bookmarks=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.BOOKMARK)),
            reactions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.REACTION)),
            video_starts=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.VIDEO_START)),
            video_completes=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.VIDEO_COMPLETE)),
            total_dwell_seconds=Sum('dwell_seconds'),
            average_dwell_seconds=Avg('dwell_seconds', filter=Q(dwell_seconds__gt=0)),
            average_scroll_depth=Avg('scroll_depth', filter=Q(scroll_depth__gt=0)),
        )
        totals = {
            key: (round(float(value or 0), 2) if key.startswith('average_') else value or 0)
            for key, value in totals.items()
        }
        totals['unique_reach'] = cls._reach(qs)
        totals['unique_viewers'] = cls._reach(qs.filter(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION))
        totals['unique_readers'] = cls._reach(qs.filter(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN))
        totals['open_rate'] = round((totals['opens'] / totals['impressions']) * 100, 2) if totals['impressions'] else 0.0
        totals['read_completion_rate'] = round((totals['read_completions'] / totals['opens']) * 100, 2) if totals['opens'] else 0.0
        totals['video_completion_rate'] = round((totals['video_completes'] / totals['video_starts']) * 100, 2) if totals['video_starts'] else 0.0
        return totals

    @staticmethod
    def _changes(current: dict, previous: dict) -> dict:
        changes = {}
        for key in ['impressions', 'opens', 'read_completions', 'shares', 'bookmarks', 'reactions', 'video_starts', 'video_completes', 'total_dwell_seconds']:
            current_value = current.get(key, 0)
            previous_value = previous.get(key, 0)
            changes[key] = round(((current_value - previous_value) / previous_value) * 100, 2) if previous_value else (100.0 if current_value else 0.0)
        return changes

    @classmethod
    def detail(cls, *, content_type: str, content_id: str, days: int = 30) -> dict | None:
        from apps.articles.models import Article
        from apps.ugc.models import UserNewsSubmission

        days = cls._days(days)
        lookup = {'article_id': content_id} if content_type == 'article' else {'submission_id': content_id}
        model = Article if content_type == 'article' else UserNewsSubmission
        content = model.objects.filter(id=content_id).first()
        if not content:
            return None
        qs = AnalyticsEvent.objects.filter(occurred_at__gte=timezone.now() - timedelta(days=days), **lookup)
        daily = list(
            qs.annotate(date=TruncDay('occurred_at'))
            .values('date')
            .annotate(
                impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
                opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
                completions=Count('id', filter=Q(event_type__in=[AnalyticsEvent.EventType.READ_COMPLETION, AnalyticsEvent.EventType.VIDEO_COMPLETE])),
                dwell_seconds=Sum('dwell_seconds'),
            )
            .order_by('date')
        )
        return {
            'content_type': content_type,
            'content_id': str(content.id),
            'title': content.title,
            'period_days': days,
            'metrics': cls._metrics(qs),
            'daily': daily,
        }

    @classmethod
    def top_content(cls, *, content_type: str = 'all', days: int = 7, limit: int = 20) -> list[dict]:
        days = cls._days(days)
        limit = max(1, min(int(limit or 20), 100))
        qs = AnalyticsEvent.objects.filter(occurred_at__gte=timezone.now() - timedelta(days=days))
        result = []
        if content_type in {'all', 'article'}:
            result.extend(cls._ranked_rows(qs.filter(article__isnull=False), 'article'))
        if content_type in {'all', 'ugc'}:
            result.extend(cls._ranked_rows(qs.filter(submission__isnull=False), 'ugc'))
        result.sort(key=lambda row: (row['score'], row['opens'], row['impressions']), reverse=True)
        return result[:limit]

    @classmethod
    def top_videos(cls, *, content_type: str = 'all', days: int = 7, limit: int = 20) -> list[dict]:
        rows = cls.top_content(content_type=content_type, days=days, limit=1000)
        videos = [row for row in rows if row['video_starts'] or row['video_completes']]
        videos.sort(key=lambda row: (row['video_watch_seconds'], row['video_completes'], row['video_starts']), reverse=True)
        return videos[:max(1, min(int(limit or 20), 100))]

    @classmethod
    def _ranked_rows(cls, qs, content_type: str) -> list[dict]:
        prefix = 'article' if content_type == 'article' else 'submission'
        rows = qs.values(f'{prefix}_id', f'{prefix}__title').annotate(
            impressions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION)),
            opens=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.ARTICLE_OPEN)),
            shares=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.SHARE)),
            bookmarks=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.BOOKMARK)),
            read_completions=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.READ_COMPLETION)),
            video_starts=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.VIDEO_START)),
            video_completes=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.VIDEO_COMPLETE)),
            video_watch_seconds=Sum('dwell_seconds', filter=Q(event_type__in=[AnalyticsEvent.EventType.VIDEO_PROGRESS, AnalyticsEvent.EventType.VIDEO_COMPLETE])),
        )
        result = []
        for row in rows:
            opens = row['opens'] or 0
            impressions = row['impressions'] or 0
            score = opens * 5 + (row['shares'] or 0) * 8 + (row['bookmarks'] or 0) * 6 + (row['read_completions'] or 0) * 6 + (row['video_completes'] or 0) * 8 + impressions
            result.append({
                'content_type': content_type,
                'content_id': str(row[f'{prefix}_id']),
                'title': row[f'{prefix}__title'] or '',
                'impressions': impressions,
                'opens': opens,
                'shares': row['shares'] or 0,
                'bookmarks': row['bookmarks'] or 0,
                'read_completions': row['read_completions'] or 0,
                'video_starts': row['video_starts'] or 0,
                'video_completes': row['video_completes'] or 0,
                'video_watch_seconds': row['video_watch_seconds'] or 0,
                'score': round(score, 2),
            })
        return result

    @classmethod
    def dashboard(cls, *, days: int = 7) -> dict:
        days = cls._days(days)
        since = timezone.now() - timedelta(days=days)
        previous_since = since - timedelta(days=days)
        current = AnalyticsEvent.objects.filter(occurred_at__gte=since)
        previous = AnalyticsEvent.objects.filter(occurred_at__gte=previous_since, occurred_at__lt=since)
        current_metrics = cls._metrics(current)
        previous_metrics = cls._metrics(previous)
        return {
            'period_days': days,
            'current': current_metrics,
            'previous': previous_metrics,
            'change_percent': cls._changes(current_metrics, previous_metrics),
            'articles': cls._metrics(current.filter(article__isnull=False)),
            'ugc': cls._metrics(current.filter(submission__isnull=False)),
            'top_content': cls.top_content(days=days, limit=10),
            'top_videos': cls.top_videos(days=days, limit=10),
        }

from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.query_params import query_int
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from drf_spectacular.types import OpenApiTypes

from apps.analytics.models import AnalyticsEvent, DailyArticleStats
from apps.analytics.serializers import (
    AnalyticsDimensionRowSerializer,
    EditorialOverviewSerializer,
    FeedAnalyticsSerializer,
    NotificationAnalyticsRowSerializer,
    RecommendationAnalyticsSerializer,
    SearchAnalyticsSerializer,
    RankingDebugSerializer,
    TrendRowSerializer,
)
from apps.analytics.services import ContentPerformanceService, EditorialAnalyticsService
from apps.articles.models import Article
from apps.core.permissions import IsAdminUser
from apps.notifications.models import Notification, NotificationLog
from apps.polls.models import UserVote
from apps.search.models import SearchLog
from apps.ugc.models import UGCAnalytics, UserNewsSubmission


User = get_user_model()


class AnalyticsAdminDashboardView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Admin analytics dashboard summary.')},
    )
    def get(self, request):
        days = max(1, min(query_int(request, 'days', 7, min_value=1, max_value=90), 90))
        today = timezone.localdate()
        since = today - timedelta(days=days - 1)
        range_start = timezone.make_aware(datetime.combine(since, time.min))
        range_end = timezone.make_aware(datetime.combine(today + timedelta(days=1), time.min))

        daily = {
            since + timedelta(days=offset): {
                'date': (since + timedelta(days=offset)).isoformat(),
                'views': 0,
                'bookmarks': 0,
                'poll_votes': 0,
            }
            for offset in range(days)
        }

        event_rows = (
            AnalyticsEvent.objects
            .filter(
                occurred_at__gte=range_start,
                occurred_at__lt=range_end,
                event_type__in=[
                    AnalyticsEvent.EventType.ARTICLE_OPEN,
                    AnalyticsEvent.EventType.BOOKMARK,
                ],
            )
            .annotate(event_date=TruncDate('occurred_at', tzinfo=timezone.get_current_timezone()))
            .values('event_date', 'event_type')
            .annotate(total=Count('id'))
            .order_by()
        )
        for row in event_rows:
            bucket = daily.get(row['event_date'])
            if not bucket:
                continue
            metric = 'views' if row['event_type'] == AnalyticsEvent.EventType.ARTICLE_OPEN else 'bookmarks'
            bucket[metric] = row['total']

        vote_rows = (
            UserVote.objects
            .filter(created_at__gte=range_start, created_at__lt=range_end)
            .annotate(vote_date=TruncDate('created_at', tzinfo=timezone.get_current_timezone()))
            .values('vote_date')
            .annotate(total=Count('id'))
            .order_by()
        )
        for row in vote_rows:
            bucket = daily.get(row['vote_date'])
            if bucket:
                bucket['poll_votes'] = row['total']

        daily_rows = list(daily.values())
        snapshot_since = today - timedelta(days=days)
        content_totals = DailyArticleStats.objects.filter(date__gte=snapshot_since).aggregate(
            views=Sum('views'),
            bookmarks=Sum('bookmarks_added'),
            poll_votes=Sum('poll_votes'),
        )
        return Response({
            'period_days': days,
            'users': {'total': User.objects.count(), 'active': User.objects.filter(is_active=True).count()},
            'content': content_totals,
            'daily': daily_rows,
            'ugc': {'total': UserNewsSubmission.objects.count()},
            'search': {'total_queries': SearchLog.objects.count(), 'zero_results': SearchLog.objects.filter(result_count=0).count()},
            'notifications': {'total': Notification.objects.count(), 'delivery_logs': NotificationLog.objects.count()},
        })


class AnalyticsContentAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Content analytics summary and top articles.')},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        since = timezone.now().date() - timedelta(days=days)
        top_articles = (
            DailyArticleStats.objects
            .filter(date__gte=since)
            .values('article__id', 'article__title', 'article__slug')
            .annotate(total_views=Sum('views'), total_bookmarks=Sum('bookmarks_added'), total_votes=Sum('poll_votes'))
            .order_by('-total_views')[:20]
        )
        return Response({
            'period_days': days,
            'article_statuses': {
                item['status']: item['count']
                for item in Article.all_objects.values('status').annotate(count=Count('id')).order_by()
            },
            'top_articles': list(top_articles),
        })


class AnalyticsUGCAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='UGC moderation analytics summary.')},
    )
    def get(self, request):
        latest_snapshot = UGCAnalytics.objects.order_by('-snapshot_date').first()
        return Response({
            'by_status': {
                item['status']: item['count']
                for item in UserNewsSubmission.objects.values('status').annotate(count=Count('id')).order_by()
            },
            'duplicate_flagged': UserNewsSubmission.objects.filter(duplicate_flagged=True).count(),
            'latest_snapshot': {
                'snapshot_date': latest_snapshot.snapshot_date,
                'submission_views': latest_snapshot.submission_views,
                'submission_clicks': latest_snapshot.submission_clicks,
                'report_count': latest_snapshot.report_count,
            } if latest_snapshot else None,
        })


class ContentPerformanceDashboardAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'], parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)])
    def get(self, request):
        return Response(ContentPerformanceService.dashboard(days=request.query_params.get('days', 7)))


class ContentPerformanceDetailAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'], parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)])
    def get(self, request, content_type, content_id):
        if content_type not in {'article', 'ugc'}:
            return Response({'detail': 'content_type must be article or ugc.'}, status=400)
        result = ContentPerformanceService.detail(
            content_type=content_type,
            content_id=str(content_id),
            days=request.query_params.get('days', 30),
        )
        if result is None:
            return Response({'detail': 'Content not found.'}, status=404)
        return Response(result)


class TopContentAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'])
    def get(self, request):
        content_type = request.query_params.get('type', 'all')
        if content_type not in {'all', 'article', 'ugc'}:
            return Response({'detail': 'type must be all, article, or ugc.'}, status=400)
        return Response(ContentPerformanceService.top_content(
            content_type=content_type,
            days=request.query_params.get('days', 7),
            limit=request.query_params.get('limit', 20),
        ))


class TopVideosAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'])
    def get(self, request):
        content_type = request.query_params.get('type', 'all')
        if content_type not in {'all', 'article', 'ugc'}:
            return Response({'detail': 'type must be all, article, or ugc.'}, status=400)
        return Response(ContentPerformanceService.top_videos(
            content_type=content_type,
            days=request.query_params.get('days', 7),
            limit=request.query_params.get('limit', 20),
        ))


class AnalyticsSearchAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Search analytics summary.')},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        since = timezone.now() - timedelta(days=days)
        return Response({
            'period_days': days,
            'total_queries': SearchLog.objects.filter(created_at__gte=since).count(),
            'zero_result_queries': SearchLog.objects.filter(created_at__gte=since, result_count=0).count(),
            'anonymized_queries': SearchLog.objects.filter(created_at__gte=since, is_anonymized=True).count(),
        })


class AnalyticsNotificationsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Notification analytics summary.')},
    )
    def get(self, request):
        return Response({
            'by_status': {
                item['status']: item['count']
                for item in Notification.objects.values('status').annotate(count=Count('id')).order_by()
            },
            'delivery_logs': {
                item['status']: item['count']
                for item in NotificationLog.objects.values('status').annotate(count=Count('id')).order_by()
            },
        })


class EditorialOverviewAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)],
        responses={200: EditorialOverviewSerializer},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        return Response(EditorialAnalyticsService.overview(days=days))


class EditorialLocationAnalyticsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[
            OpenApiParameter('days', OpenApiTypes.INT, required=False),
            OpenApiParameter('level', OpenApiTypes.STR, required=False, description='state, district, subdistrict, or village'),
            OpenApiParameter('limit', OpenApiTypes.INT, required=False),
        ],
        responses={200: AnalyticsDimensionRowSerializer(many=True)},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        level = request.query_params.get('level') or 'district'
        limit = query_int(request, 'limit', 20, min_value=1, max_value=100)
        if level not in {'state', 'district', 'subdistrict', 'village'}:
            level = 'district'
        return Response(EditorialAnalyticsService.top_dimension(dimension=level, days=days, limit=limit))


class EditorialCategoryAnalyticsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False), OpenApiParameter('limit', OpenApiTypes.INT, required=False)],
        responses={200: AnalyticsDimensionRowSerializer(many=True)},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        limit = query_int(request, 'limit', 20, min_value=1, max_value=100)
        return Response(EditorialAnalyticsService.top_dimension(dimension='category', days=days, limit=limit))


class EditorialTrendingStoriesAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[
            OpenApiParameter('days', OpenApiTypes.INT, required=False),
            OpenApiParameter('limit', OpenApiTypes.INT, required=False),
            OpenApiParameter('state_id', OpenApiTypes.UUID, required=False),
            OpenApiParameter('district_id', OpenApiTypes.UUID, required=False),
            OpenApiParameter('subdistrict_id', OpenApiTypes.UUID, required=False),
            OpenApiParameter('village_id', OpenApiTypes.UUID, required=False),
            OpenApiParameter('category_id', OpenApiTypes.UUID, required=False),
        ],
        responses={200: AnalyticsDimensionRowSerializer(many=True)},
    )
    def get(self, request):
        days = query_int(request, 'days', 2, min_value=1, max_value=90)
        limit = query_int(request, 'limit', 20, min_value=1, max_value=100)
        filters = {key: request.query_params.get(key) for key in ['state_id', 'district_id', 'subdistrict_id', 'village_id', 'category_id'] if request.query_params.get(key)}
        return Response(EditorialAnalyticsService.trending_stories(days=days, limit=limit, **filters))


class EditorialNotificationAnalyticsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False), OpenApiParameter('limit', OpenApiTypes.INT, required=False)],
        responses={200: NotificationAnalyticsRowSerializer(many=True)},
    )
    def get(self, request):
        from django.db.models import Count, Q
        from apps.analytics.models import AnalyticsEvent

        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        limit = query_int(request, 'limit', 20, min_value=1, max_value=100)
        since = timezone.now() - timedelta(days=max(1, min(days, 90)))
        rows = (
            AnalyticsEvent.objects
            .filter(occurred_at__gte=since, notification__isnull=False)
            .values('notification_id', 'notification__title')
            .annotate(
                delivered=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_DELIVERED)),
                opened=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_OPENED)),
                dismissed=Count('id', filter=Q(event_type=AnalyticsEvent.EventType.NOTIFICATION_DISMISSED)),
            )
            .order_by('-delivered', '-opened')[:limit]
        )
        return Response([
            {
                'notification_id': str(row['notification_id']),
                'title': row['notification__title'] or '',
                'delivered': row['delivered'],
                'opened': row['opened'],
                'dismissed': row['dismissed'],
                'ctr': round((row['opened'] / row['delivered']) * 100, 2) if row['delivered'] else 0.0,
            }
            for row in rows
        ])


class EditorialFeedAnalyticsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'], parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)], responses={200: FeedAnalyticsSerializer})
    def get(self, request):
        overview = EditorialAnalyticsService.overview(days=query_int(request, 'days', 7, min_value=1, max_value=90))
        impressions = overview['article_impressions']
        opens = overview['article_opens']
        return Response({
            'period_days': overview['period_days'],
            'feed_refreshes': overview['feed_refreshes'],
            'article_impressions': impressions,
            'article_opens': opens,
            'ctr': round((opens / impressions) * 100, 2) if impressions else 0.0,
        })


class EditorialSearchAnalyticsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'], parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)], responses={200: SearchAnalyticsSerializer})
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        since = timezone.now() - timedelta(days=max(1, min(days, 90)))
        top_queries = list(
            SearchLog.objects.filter(created_at__gte=since)
            .values('keyword')
            .annotate(count=Count('id'))
            .order_by('-count')[:20]
        )
        return Response({
            'period_days': days,
            'total_queries': SearchLog.objects.filter(created_at__gte=since).count(),
            'zero_result_queries': SearchLog.objects.filter(created_at__gte=since, result_count=0).count(),
            'top_queries': top_queries,
        })


class EditorialRecommendationAnalyticsAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Analytics'], parameters=[OpenApiParameter('days', OpenApiTypes.INT, required=False)], responses={200: RecommendationAnalyticsSerializer})
    def get(self, request):
        from apps.articles.models import RecommendationStats

        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        since = timezone.now().date() - timedelta(days=max(1, min(days, 90)))
        totals = RecommendationStats.objects.filter(date__gte=since).aggregate(
            impressions=Sum('impressions'),
            clicks=Sum('clicks'),
            dwell_seconds=Sum('dwell_seconds'),
        )
        impressions = totals['impressions'] or 0
        clicks = totals['clicks'] or 0
        return Response({
            'period_days': days,
            'impressions': impressions,
            'clicks': clicks,
            'dwell_seconds': totals['dwell_seconds'] or 0,
            'ctr': round((clicks / impressions) * 100, 2) if impressions else 0.0,
        })


class EditorialTrendListAdminView(APIView):
    permission_classes = [IsAdminUser]
    trend_type = 'story'

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[
            OpenApiParameter('window', OpenApiTypes.STR, required=False, description='5m, 15m, 30m, 1h, 6h, 24h, 7d'),
            OpenApiParameter('limit', OpenApiTypes.INT, required=False),
        ],
        responses={200: TrendRowSerializer(many=True)},
    )
    def get(self, request):
        from apps.analytics.trends import TrendDetectionService, TREND_WINDOW_SECONDS

        window = request.query_params.get('window') or '1h'
        if window not in TREND_WINDOW_SECONDS:
            window = '1h'
        limit = max(1, min(query_int(request, 'limit', 20, min_value=1, max_value=100), 100))
        return Response(TrendDetectionService.cached_trends(trend_type=self.trend_type, window=window, limit=limit))


class EditorialTrendStoriesAdminView(EditorialTrendListAdminView):
    trend_type = 'story'


class EditorialTrendCategoriesAdminView(EditorialTrendListAdminView):
    trend_type = 'category'


class EditorialTrendLocationsAdminView(EditorialTrendListAdminView):
    trend_type = 'location'


class EditorialTrendSearchesAdminView(EditorialTrendListAdminView):
    trend_type = 'search'


class EditorialTrendBreakingCandidatesAdminView(EditorialTrendListAdminView):
    trend_type = 'breaking_candidate'


class EditorialTrendTopicsAdminView(EditorialTrendListAdminView):
    trend_type = 'topic'


class EditorialTrendAuthorsAdminView(EditorialTrendListAdminView):
    trend_type = 'author'


class EditorialRankingDebugAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Analytics'],
        parameters=[
            OpenApiParameter('user_id', OpenApiTypes.UUID, required=False),
            OpenApiParameter('limit', OpenApiTypes.INT, required=False),
        ],
        responses={200: RankingDebugSerializer},
    )
    def get(self, request):
        from django.contrib.auth import get_user_model
        from apps.analytics.personalization import AIPersonalizationRankingService
        from apps.articles.models import Article

        user = None
        user_id = request.query_params.get('user_id')
        if user_id:
            user = get_user_model().objects.filter(id=user_id, is_active=True).first()
        limit = max(1, min(query_int(request, 'limit', 20, min_value=1, max_value=100), 50))
        articles = list(
            Article.objects.filter(status=Article.StatusChoice.PUBLISHED)
            .select_related(
                'category', 'author', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village',
                'canonical_village__subdistrict', 'canonical_village__subdistrict__district', 'canonical_village__subdistrict__district__state',
                'canonical_subdistrict__district', 'canonical_subdistrict__district__state', 'canonical_district__state',
            )
            .order_by('-published_at')[:limit]
        )
        ranked = AIPersonalizationRankingService.rank_articles(articles, user=user, explain=True)[:limit]
        return Response({
            'user_id': str(getattr(user, 'id', '') or ''),
            'results': [
                {
                    'article_id': str(item.article.id),
                    'title': item.article.title,
                    'score': round(item.score, 4),
                    'breakdown': item.breakdown,
                }
                for item in ranked
            ],
        })

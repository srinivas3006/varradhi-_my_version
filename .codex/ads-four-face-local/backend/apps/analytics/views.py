"""
Analytics views — admin only.
"""
import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.permissions import AllowAny, IsAuthenticated
from django.db.models import Sum, Count, Avg
from django.utils import timezone
from datetime import timedelta
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from drf_spectacular.types import OpenApiTypes

from apps.core.permissions import IsAdminUser
from apps.core.query_params import query_int
from .models import DailyArticleStats, UserPreference
from .serializers import AnalyticsEventAcceptedSerializer, AnalyticsEventBulkIngestSerializer, AnalyticsEventIngestSerializer
from .services import AnalyticsEventService

logger = logging.getLogger(__name__)


class ContentAnalyticsDashboardView(APIView):
    """
    GET /api/v1/analytics/dashboard/?days=7
    Admin: top articles, total views, bookmark trends.
    """
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Analytics'],
        parameters=[OpenApiParameter(name='days', type=int, location=OpenApiParameter.QUERY, required=False)],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Content analytics dashboard.')},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        since = timezone.now().date() - timedelta(days=days)

        # Top 10 articles by views in date range
        top_articles = (
            DailyArticleStats.objects
            .filter(date__gte=since)
            .values('article__title', 'article__slug')
            .annotate(
                total_views=Sum('views'),
                total_bookmarks=Sum('bookmarks_added'),
                total_votes=Sum('poll_votes'),
            )
            .order_by('-total_views')[:10]
        )

        # Aggregate totals
        totals = DailyArticleStats.objects.filter(date__gte=since).aggregate(
            total_views=Sum('views'),
            total_bookmarks=Sum('bookmarks_added'),
            total_votes=Sum('poll_votes'),
        )

        return Response({
            'period_days': days,
            'totals': totals,
            'top_articles': list(top_articles),
        })


class UserPreferenceAdminView(APIView):
    """
    GET /api/v1/analytics/user-preferences/
    Admin: category popularity across all users.
    """
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Analytics'], responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='User preference distribution.')})
    def get(self, request):
        # Aggregate category weights across all users
        # Returns which categories are most popular platform-wide
        preferences = UserPreference.objects.values_list('category_weights', flat=True)

        category_totals = {}
        user_count = 0

        for weights in preferences:
            if not weights:
                continue
            user_count += 1
            for category, weight in weights.items():
                category_totals[category] = category_totals.get(category, 0) + weight

        # Average weight per category
        category_averages = {
            cat: round(total / user_count, 3)
            for cat, total in category_totals.items()
        } if user_count > 0 else {}

        sorted_categories = sorted(
            category_averages.items(),
            key=lambda x: x[1],
            reverse=True,
        )

        return Response({
            'total_users_with_preferences': user_count,
            'category_popularity': [
                {'category': cat, 'average_weight': weight}
                for cat, weight in sorted_categories
            ],
        })


class AnalyticsEventIngestView(APIView):
    """POST /api/v1/analytics/events/ - fire-and-forget client analytics event."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'analytics_event'

    @extend_schema(
        auth=[],
        tags=['Analytics'],
        request=AnalyticsEventIngestSerializer,
        responses={202: AnalyticsEventAcceptedSerializer},
    )
    def post(self, request):
        serializer = AnalyticsEventIngestSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        AnalyticsEventService.enqueue_event(data=serializer.validated_data, user=user)
        return Response({'status': 'accepted'}, status=202)


class AnalyticsEventBulkIngestView(APIView):
    """POST /api/v1/analytics/events/bulk/ - offline-safe batch analytics flush."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'analytics_event'

    @extend_schema(
        auth=[],
        tags=['Analytics'],
        request=AnalyticsEventBulkIngestSerializer,
        responses={202: AnalyticsEventAcceptedSerializer},
    )
    def post(self, request):
        serializer = AnalyticsEventBulkIngestSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        accepted = 0
        for event in serializer.validated_data['events']:
            AnalyticsEventService.enqueue_event(data=event, user=user)
            accepted += 1
        return Response({'status': 'accepted', 'accepted_count': accepted}, status=202)

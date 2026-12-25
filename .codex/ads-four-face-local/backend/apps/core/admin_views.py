from django.contrib.auth import get_user_model
from django.db.models import Count
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema

from apps.articles.models import Article, LiveNews
from apps.ads.models import AdBanner, AdvertisementBooking
from apps.cms.models import CMSPage
from apps.core.permissions import IsAdminUser
from apps.notifications.models import Notification
from apps.polls.models import Poll
from apps.posters.models import Poster
from apps.search.models import SearchLog
from apps.ugc.models import UserNewsSubmission


User = get_user_model()


def _count_by_status(queryset):
    return {
        item['status']: item['count']
        for item in queryset.values('status').annotate(count=Count('id')).order_by()
    }


class DashboardSummaryView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Dashboard'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Admin dashboard summary counts.')},
    )
    def get(self, request):
        article_counts = _count_by_status(Article.all_objects.filter(deleted_at__isnull=True))
        ugc_counts = _count_by_status(UserNewsSubmission.objects.all())
        notification_counts = _count_by_status(Notification.objects.all())
        top_search_terms = list(
            SearchLog.objects.values('keyword')
            .annotate(count=Count('id'))
            .order_by('-count', 'keyword')[:5]
        )
        return Response({
            'users': {
                'total': User.objects.count(),
                'active': User.objects.filter(is_active=True).count(),
                'inactive': User.objects.filter(is_active=False).count(),
                'admins': User.objects.filter(is_admin=True).count(),
                'contributors': User.objects.filter(is_contributor=True).count(),
            },
            'articles': {
                'total': Article.all_objects.filter(deleted_at__isnull=True).count(),
                'published': article_counts.get(Article.StatusChoice.PUBLISHED, 0),
                'scheduled': article_counts.get(Article.StatusChoice.SCHEDULED, 0),
                'by_status': article_counts,
            },
            'workflow': article_counts,
            'ugc': {
                'total': UserNewsSubmission.objects.count(),
                'pending': sum(ugc_counts.get(status, 0) for status in [
                    UserNewsSubmission.Status.PENDING,
                    UserNewsSubmission.Status.PENDING_REVIEW,
                    UserNewsSubmission.Status.UNDER_REVIEW,
                    UserNewsSubmission.Status.FLAGGED,
                ]),
                'approved': ugc_counts.get(UserNewsSubmission.Status.APPROVED, 0),
                'rejected': ugc_counts.get(UserNewsSubmission.Status.REJECTED, 0),
                'by_status': ugc_counts,
            },
            'live_news': {
                'total': LiveNews.objects.count(),
                'active': LiveNews.objects.filter(is_active=True).count(),
                'inactive': LiveNews.objects.filter(is_active=False).count(),
            },
            'notifications': {
                'total': Notification.objects.count(),
                'sent': notification_counts.get(Notification.StatusChoice.SENT, 0),
                'by_status': notification_counts,
            },
            'ads': {
                'total': AdBanner.all_objects.filter(deleted_at__isnull=True).count(),
                'active': AdBanner.objects.filter(is_active=True).count(),
                'pending_bookings': AdvertisementBooking.objects.filter(status=AdvertisementBooking.Status.PENDING).count(),
            },
            'search': {
                'total': SearchLog.objects.count(),
                'top_terms': top_search_terms,
            },
            'content': {
                'posters': Poster.objects.count(),
                'polls': Poll.all_objects.filter(deleted_at__isnull=True).count(),
                'cms_pages': CMSPage.objects.count(),
            },
        })


class DashboardQueuesView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Dashboard'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Admin moderation and processing queue counts.')},
    )
    def get(self, request):
        article_queue_statuses = [
            Article.StatusChoice.DRAFT,
            Article.StatusChoice.IN_REVIEW,
            Article.StatusChoice.APPROVED,
            Article.StatusChoice.SCHEDULED,
        ]
        ugc_queue_statuses = [
            UserNewsSubmission.Status.PENDING,
            UserNewsSubmission.Status.PENDING_REVIEW,
            UserNewsSubmission.Status.UNDER_REVIEW,
            UserNewsSubmission.Status.FLAGGED,
        ]
        notification_queue_statuses = [
            Notification.StatusChoice.PENDING,
            Notification.StatusChoice.PROCESSING,
            Notification.StatusChoice.FAILED,
            Notification.StatusChoice.PARTIAL,
        ]
        return Response({
            'articles': {
                status: Article.all_objects.filter(deleted_at__isnull=True, status=status).count()
                for status in article_queue_statuses
            },
            'ugc': {
                status: UserNewsSubmission.objects.filter(status=status).count()
                for status in ugc_queue_statuses
            },
            'live_news': {
                'active': LiveNews.objects.filter(is_active=True).count(),
            },
            'notifications': {
                status: Notification.objects.filter(status=status).count()
                for status in notification_queue_statuses
            },
        })

from django.db.models import Count, Prefetch

from apps.ugc.models import UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.services.feed_adapter_service import UGCFeedAdapterService


def get_ugc_feed_queryset(
    user=None,
    location: dict | None = None,
    scope: str = 'main',
    language: str = 'all',
):
    return UGCFeedAdapterService.get_approved_ugc_queryset(
        user=user,
        location=location,
        scope=scope,
        language=language,
    )


def get_moderation_queue_queryset(filters: dict | None = None):
    filters = filters or {}
    queryset = (
        UserNewsSubmission.objects
        .select_related('user', 'user__ugc_profile')
        .prefetch_related(Prefetch('media_items', queryset=UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')))
        .annotate(report_count=Count('reports'))
    )

    if filters.get('status'):
        queryset = queryset.filter(status=filters['status'])
    if filters.get('district'):
        queryset = queryset.filter(district__iexact=filters['district'])
    if filters.get('duplicate_flagged') in {'true', 'false'}:
        queryset = queryset.filter(duplicate_flagged=(filters['duplicate_flagged'] == 'true'))
    if filters.get('report_count') == 'reported':
        queryset = queryset.filter(report_count__gt=0)
    elif filters.get('report_count') == 'unreported':
        queryset = queryset.filter(report_count=0)
    if filters.get('created_at'):
        queryset = queryset.filter(created_at__date=filters['created_at'])

    return queryset.order_by('-created_at', '-id')

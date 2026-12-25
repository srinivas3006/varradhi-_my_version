from django.db.models import Count, Q
from django.utils import timezone

from apps.analytics.models import AnalyticsEvent
from apps.ugc.models import SubmissionReport, UGCAnalytics, UGCUserProfile, UserNewsSubmission


class UGCAnalyticsService:
    @staticmethod
    def create_snapshot(snapshot_date=None) -> UGCAnalytics:
        snapshot_date = snapshot_date or timezone.localdate()
        submissions = UserNewsSubmission.objects.all()
        total = submissions.count()
        approved = submissions.filter(status=UserNewsSubmission.Status.APPROVED).count()
        rejected = submissions.filter(status=UserNewsSubmission.Status.REJECTED).count()
        trust_distribution = {
            row['reporter_level']: row['count']
            for row in UGCUserProfile.objects.values('reporter_level').annotate(count=Count('id'))
        }
        analytics, _created = UGCAnalytics.objects.update_or_create(
            snapshot_date=snapshot_date,
            defaults={
                'submission_views': AnalyticsEvent.objects.filter(
                    submission__isnull=False,
                    event_type=AnalyticsEvent.EventType.ARTICLE_IMPRESSION,
                ).count(),
                'submission_clicks': AnalyticsEvent.objects.filter(
                    submission__isnull=False,
                    event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
                ).count(),
                'approval_rate': (approved / total) if total else 0,
                'rejection_rate': (rejected / total) if total else 0,
                'report_count': SubmissionReport.objects.count(),
                'trust_distribution': trust_distribution,
            },
        )
        return analytics

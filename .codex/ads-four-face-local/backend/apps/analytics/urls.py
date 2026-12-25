from django.urls import path
from .views import AnalyticsEventBulkIngestView, AnalyticsEventIngestView, ContentAnalyticsDashboardView, UserPreferenceAdminView

urlpatterns = [
    path('events/',             AnalyticsEventIngestView.as_view(),         name='analytics-event-ingest'),
    path('events/bulk/',        AnalyticsEventBulkIngestView.as_view(),     name='analytics-event-bulk-ingest'),
    path('dashboard/',          ContentAnalyticsDashboardView.as_view(),    name='analytics-dashboard'),
    path('user-preferences/',   UserPreferenceAdminView.as_view(),           name='analytics-user-preferences'),
]

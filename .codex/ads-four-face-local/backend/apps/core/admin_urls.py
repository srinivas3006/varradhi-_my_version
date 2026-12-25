from django.urls import path

from apps.core.admin_views import DashboardQueuesView, DashboardSummaryView


urlpatterns = [
    path('summary/', DashboardSummaryView.as_view(), name='admin-dashboard-summary'),
    path('queues/', DashboardQueuesView.as_view(), name='admin-dashboard-queues'),
]

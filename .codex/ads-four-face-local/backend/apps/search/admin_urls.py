from django.urls import path

from apps.search.admin_views import (
    SearchAdminTrendingView,
    SearchAdminZeroResultsView,
    SearchLogAdminListView,
    SearchLogAnonymizeAdminView,
)


urlpatterns = [
    path('logs/', SearchLogAdminListView.as_view(), name='admin-search-logs'),
    path('logs/anonymize/', SearchLogAnonymizeAdminView.as_view(), name='admin-search-logs-anonymize'),
    path('trending/', SearchAdminTrendingView.as_view(), name='admin-search-trending'),
    path('zero-results/', SearchAdminZeroResultsView.as_view(), name='admin-search-zero-results'),
]

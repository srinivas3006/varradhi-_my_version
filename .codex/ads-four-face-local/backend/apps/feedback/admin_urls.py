from django.urls import path

from .views import FeedbackAdminDetailView, FeedbackAdminListView, FeedbackAdminStatisticsView

urlpatterns = [
    path('', FeedbackAdminListView.as_view(), name='admin-feedback-list'),
    path('statistics/', FeedbackAdminStatisticsView.as_view(), name='admin-feedback-statistics'),
    path('<uuid:feedback_id>/', FeedbackAdminDetailView.as_view(), name='admin-feedback-detail'),
]

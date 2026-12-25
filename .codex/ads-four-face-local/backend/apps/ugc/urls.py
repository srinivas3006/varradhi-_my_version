from django.urls import path

from apps.ugc.admin_views import UGCAdminBrandedMediaUploadView
from apps.ugc.views import (
    ReportSubmissionView,
    ReporterDashboardView,
    ReporterSubmissionStatusView,
    ReporterSubmissionsView,
    SendOTPView,
    SubmitNewsView,
    UGCFeedView,
    UGCDetailView,
    UGCBookmarkToggleView,
    UGCReactionView,
    UGCModerationQueueView,
    UploadMediaView,
    VerifyFirebasePhoneView,
    VerifyOTPView,
)


urlpatterns = [
    path('<uuid:submission_id>/reaction/', UGCReactionView.as_view(), name='ugc-reaction'),
    path('<uuid:submission_id>/bookmark/toggle/', UGCBookmarkToggleView.as_view(), name='ugc-bookmark-toggle'),
    path('<uuid:submission_id>/', UGCDetailView.as_view(), name='ugc-detail'),
    path('send-otp/', SendOTPView.as_view(), name='ugc-send-otp'),
    path('verify-otp/', VerifyOTPView.as_view(), name='ugc-verify-otp'),
    path('verify-firebase-phone/', VerifyFirebasePhoneView.as_view(), name='ugc-verify-firebase-phone'),
    path('submit/', SubmitNewsView.as_view(), name='ugc-submit'),
    path('upload-media/', UploadMediaView.as_view(), name='ugc-upload-media'),
    path('report/', ReportSubmissionView.as_view(), name='ugc-report'),
    path('feed/', UGCFeedView.as_view(), name='ugc-feed'),
    path('admin/submissions/<uuid:submission_id>/branded-media/', UGCAdminBrandedMediaUploadView.as_view(), name='ugc-admin-branded-media'),
    path('reporter/dashboard/', ReporterDashboardView.as_view(), name='ugc-reporter-dashboard'),
    path('reporter/submissions/', ReporterSubmissionsView.as_view(), name='ugc-reporter-submissions'),
    path('reporter/submissions/<uuid:submission_id>/status/', ReporterSubmissionStatusView.as_view(), name='ugc-reporter-submission-status'),
    path('moderation/queue/', UGCModerationQueueView.as_view(), name='ugc-moderation-queue'),
]

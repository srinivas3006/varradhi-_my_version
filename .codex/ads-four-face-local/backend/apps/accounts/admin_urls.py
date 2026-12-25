from django.urls import path

from apps.accounts.admin_views import (
    AccountDeletionRequestAdminApproveView,
    AccountDeletionRequestAdminDetailView,
    AccountDeletionRequestAdminListView,
    AccountDeletionRequestAdminRejectView,
    UserAdminActivateView,
    UserAdminActionLogListView,
    UserAdminDeactivateView,
    UserAdminDetailView,
    UserAdminFollowedLocationListView,
    UserAdminForceLogoutView,
    UserAdminGlobalSessionListView,
    PasswordResetAuditAdminListView,
    UserAdminRecentLocationListView,
    UserAdminListView,
    UserAdminSessionListView,
    UserAdminSessionRevokeView,
)

urlpatterns = [
    path('', UserAdminListView.as_view(), name='admin-user-list'),
    path('sessions/', UserAdminGlobalSessionListView.as_view(), name='admin-user-global-session-list'),
    path('password-reset-audits/', PasswordResetAuditAdminListView.as_view(), name='admin-password-reset-audit-list'),
    path('action-logs/', UserAdminActionLogListView.as_view(), name='admin-user-action-log-list'),
    path('deletion-requests/', AccountDeletionRequestAdminListView.as_view(), name='admin-account-deletion-request-list'),
    path('deletion-requests/<uuid:request_id>/', AccountDeletionRequestAdminDetailView.as_view(), name='admin-account-deletion-request-detail'),
    path('deletion-requests/<uuid:request_id>/approve/', AccountDeletionRequestAdminApproveView.as_view(), name='admin-account-deletion-request-approve'),
    path('deletion-requests/<uuid:request_id>/reject/', AccountDeletionRequestAdminRejectView.as_view(), name='admin-account-deletion-request-reject'),
    path('<uuid:user_id>/', UserAdminDetailView.as_view(), name='admin-user-detail'),
    path('<uuid:user_id>/activate/', UserAdminActivateView.as_view(), name='admin-user-activate'),
    path('<uuid:user_id>/deactivate/', UserAdminDeactivateView.as_view(), name='admin-user-deactivate'),
    path('<uuid:user_id>/sessions/', UserAdminSessionListView.as_view(), name='admin-user-session-list'),
    path('<uuid:user_id>/sessions/<uuid:session_id>/revoke/', UserAdminSessionRevokeView.as_view(), name='admin-user-session-revoke'),
    path('<uuid:user_id>/locations/followed/', UserAdminFollowedLocationListView.as_view(), name='admin-user-followed-location-list'),
    path('<uuid:user_id>/locations/recent/', UserAdminRecentLocationListView.as_view(), name='admin-user-recent-location-list'),
    path('<uuid:user_id>/force-logout/', UserAdminForceLogoutView.as_view(), name='admin-user-force-logout'),
]

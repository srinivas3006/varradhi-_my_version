from django.urls import path

from apps.core.system_admin_views import (
    AdminRetentionPolicyDetailView,
    AdminRetentionPolicyListCreateView,
    AdminSystemHealthView,
    AdminSystemReadinessView,
    AdminSystemReleaseAuditView,
)

urlpatterns = [
    path('health/', AdminSystemHealthView.as_view(), name='admin-system-health'),
    path('readiness/', AdminSystemReadinessView.as_view(), name='admin-system-readiness'),
    path('release-audit/', AdminSystemReleaseAuditView.as_view(), name='admin-system-release-audit'),
    path('retention-policies/', AdminRetentionPolicyListCreateView.as_view(), name='admin-retention-policy-list-create'),
    path('retention-policies/<int:policy_id>/', AdminRetentionPolicyDetailView.as_view(), name='admin-retention-policy-detail'),
]

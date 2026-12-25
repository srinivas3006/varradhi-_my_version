from django.urls import path

from apps.notifications.admin_views import (
    NotificationAdminCancelView,
    NotificationAdminDetailView,
    NotificationAdminListView,
    NotificationAdminRetryFailedView,
    NotificationAdminSendView,
    NotificationAdminTargetPreviewView,
    NotificationLogAdminListView,
    NotificationPreferenceAdminListView,
    NotificationSubscriptionAdminDetailView,
    NotificationSubscriptionAdminListView,
    UserNotificationAdminDetailView,
    UserNotificationAdminListView,
)


urlpatterns = [
    path('', NotificationAdminListView.as_view(), name='admin-notification-list'),
    path('send/', NotificationAdminSendView.as_view(), name='admin-notification-send'),
    path('target-preview/', NotificationAdminTargetPreviewView.as_view(), name='admin-notification-target-preview'),
    path('logs/', NotificationLogAdminListView.as_view(), name='admin-notification-log-list'),
    path('preferences/', NotificationPreferenceAdminListView.as_view(), name='admin-notification-preference-list'),
    path('subscriptions/', NotificationSubscriptionAdminListView.as_view(), name='admin-notification-subscription-list'),
    path('subscriptions/<uuid:subscription_id>/', NotificationSubscriptionAdminDetailView.as_view(), name='admin-notification-subscription-detail'),
    path('user-notifications/', UserNotificationAdminListView.as_view(), name='admin-user-notification-list'),
    path('user-notifications/<uuid:user_notification_id>/', UserNotificationAdminDetailView.as_view(), name='admin-user-notification-detail'),
    path('<uuid:notification_id>/', NotificationAdminDetailView.as_view(), name='admin-notification-detail'),
    path('<uuid:notification_id>/retry-failed/', NotificationAdminRetryFailedView.as_view(), name='admin-notification-retry-failed'),
    path('<uuid:notification_id>/cancel/', NotificationAdminCancelView.as_view(), name='admin-notification-cancel'),
]

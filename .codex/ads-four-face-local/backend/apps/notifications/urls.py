from django.urls import path
from .views import (
    DeviceTokenUpdateView,
    GuestDeviceSessionRegisterView,
    NotificationPreferenceView, NotificationSendView, NotificationListView, NotificationDetailView,
    NotificationStatisticsView, NotificationSubscriptionDetailView, NotificationSubscriptionListCreateView,
    UserNotificationDetailView, UserNotificationInboxView,
    UserNotificationMarkReadView, UserNotificationUnreadCountView,
)
from .admin_views import NotificationAdminTargetPreviewView

urlpatterns = [
    path('device-token/', DeviceTokenUpdateView.as_view(), name='notification-device-token'),
    path('guest-device/',       GuestDeviceSessionRegisterView.as_view(), name='notification-guest-device'),
    path('send/',               NotificationSendView.as_view(),     name='notification-send'),
    path('admin/target-preview/', NotificationAdminTargetPreviewView.as_view(), name='notification-admin-target-preview'),
    path('preferences/',        NotificationPreferenceView.as_view(), name='notification-preferences'),
    path('subscriptions/',      NotificationSubscriptionListCreateView.as_view(), name='notification-subscriptions'),
    path('subscriptions/<uuid:subscription_id>/', NotificationSubscriptionDetailView.as_view(), name='notification-subscription-detail'),
    path('statistics/',         NotificationStatisticsView.as_view(), name='notification-statistics'),
    path('inbox/',              UserNotificationInboxView.as_view(), name='notification-inbox'),
    path('inbox/unread-count/', UserNotificationUnreadCountView.as_view(), name='notification-inbox-unread-count'),
    path('inbox/<uuid:user_notification_id>/', UserNotificationDetailView.as_view(), name='notification-inbox-detail'),
    path('inbox/<uuid:user_notification_id>/read/', UserNotificationMarkReadView.as_view(), name='notification-inbox-read'),
    path('',                    NotificationListView.as_view(),      name='notification-list'),
    path('<uuid:notification_id>/', NotificationDetailView.as_view(), name='notification-detail'),
]

from django.urls import path
from rest_framework.routers import SimpleRouter
from .commercial import AdvertiserViewSet, CampaignViewSet, InvoiceViewSet, PaymentViewSet, VariantViewSet

from apps.ads.views import (
    AdAdminDetailView,
    AdAdminFaceView,
    AdAdminIntelligenceView,
    AdAdminListCreateView,
    AdAdminResetMetricsView,
    AdAdminSyncMetricsView,
    AdvertisementAreaAdminDetailView,
    AdvertisementAreaAdminListCreateView,
    AdvertisementBookingAdminDetailView,
    AdvertisementBookingAdminApproveView,
    AdvertisementBookingAdminCancelView,
    AdvertisementBookingAdminRejectView,
    AdvertisementBookingAdminListView,
    AdvertisementPricingAdminDetailView,
    AdvertisementPricingAdminListCreateView,
)


router = SimpleRouter()
router.register('advertisers', AdvertiserViewSet, basename='ad-advertiser')
router.register('campaigns', CampaignViewSet, basename='ad-campaign')
router.register('variants', VariantViewSet, basename='ad-variant')
router.register('invoices', InvoiceViewSet, basename='ad-invoice')
router.register('payments', PaymentViewSet, basename='ad-payment')

urlpatterns = router.urls + [
    path('<uuid:ad_id>/faces/<str:face>/', AdAdminFaceView.as_view(), name='admin-ad-face'),
    path('', AdAdminListCreateView.as_view(), name='admin-ad-list-create'),
    path('intelligence/', AdAdminIntelligenceView.as_view(), name='admin-ad-intelligence'),
    path('areas/', AdvertisementAreaAdminListCreateView.as_view(), name='admin-ad-area-list-create'),
    path('areas/<uuid:area_id>/', AdvertisementAreaAdminDetailView.as_view(), name='admin-ad-area-detail'),
    path('pricing/', AdvertisementPricingAdminListCreateView.as_view(), name='admin-ad-pricing-list-create'),
    path('pricing/<uuid:pricing_id>/', AdvertisementPricingAdminDetailView.as_view(), name='admin-ad-pricing-detail'),
    path('bookings/', AdvertisementBookingAdminListView.as_view(), name='admin-ad-booking-list'),
    path('bookings/<uuid:booking_id>/', AdvertisementBookingAdminDetailView.as_view(), name='admin-ad-booking-detail'),
    path('bookings/<uuid:booking_id>/approve/', AdvertisementBookingAdminApproveView.as_view(), name='admin-ad-booking-approve'),
    path('bookings/<uuid:booking_id>/reject/', AdvertisementBookingAdminRejectView.as_view(), name='admin-ad-booking-reject'),
    path('bookings/<uuid:booking_id>/cancel/', AdvertisementBookingAdminCancelView.as_view(), name='admin-ad-booking-cancel'),
    path('<uuid:ad_id>/reset-metrics/', AdAdminResetMetricsView.as_view(), name='admin-ad-reset-metrics'),
    path('<uuid:ad_id>/sync-metrics/', AdAdminSyncMetricsView.as_view(), name='admin-ad-sync-metrics'),
    path('<uuid:ad_id>/', AdAdminDetailView.as_view(), name='admin-ad-detail'),
]

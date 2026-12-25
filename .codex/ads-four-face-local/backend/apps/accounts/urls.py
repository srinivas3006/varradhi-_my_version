"""
Auth URL patterns.
All mounted under /api/v1/auth/ from root urls.py.
"""
from django.urls import path
from .views import (
    RegisterView, LoginView, TokenRefreshView,
    LogoutView, PasswordChangeView, UserProfileView,
    PasswordResetConfirmView, PasswordResetRequestView, PasswordResetVerifyView,
    DeviceSessionListView, DeviceSessionRevokeView,
    AccountDeletionRequestView,
)
from .views_security import RevokeTokenView
from .location_api_views import (
    FollowedLocationDetailView, FollowedLocationListCreateView,
    GuestLocationProfileView, RecentLocationListView, SuggestedNearbyLocationView,
    UserLocationProfileView,
)

urlpatterns = [
    # ── Auth ────────────────────────────────────────────────────────────────
    path('register/',           RegisterView.as_view(),          name='auth-register'),
    path('login/',              LoginView.as_view(),              name='auth-login'),
    path('token/refresh/',      TokenRefreshView.as_view(),       name='auth-token-refresh'),
    path('logout/',             LogoutView.as_view(),             name='auth-logout'),
    path('password/change/',    PasswordChangeView.as_view(),     name='auth-password-change'),
    path('password/reset/request/', PasswordResetRequestView.as_view(), name='auth-password-reset-request'),
    path('password/reset/verify/', PasswordResetVerifyView.as_view(), name='auth-password-reset-verify'),
    path('password/reset/confirm/', PasswordResetConfirmView.as_view(), name='auth-password-reset-confirm'),

    # ── Profile ──────────────────────────────────────────────────────────────
    path('me/',                 UserProfileView.as_view(),        name='auth-me'),

    # ── Account Deletion ─────────────────────────────────────────────────────
    path('account/deletion-request/', AccountDeletionRequestView.as_view(), name='auth-account-deletion-request'),

    # ── Device Sessions ───────────────────────────────────────────────────────
    path('sessions/',               DeviceSessionListView.as_view(),   name='auth-sessions'),
    path('sessions/<uuid:session_id>/', DeviceSessionRevokeView.as_view(), name='auth-session-revoke'),
    path('revoke/', RevokeTokenView.as_view(), name='auth-revoke-token'),

    path('locations/profile/', UserLocationProfileView.as_view(), name='auth-location-profile'),
    path('locations/followed/', FollowedLocationListCreateView.as_view(), name='auth-location-followed'),
    path('locations/followed/<uuid:location_id>/', FollowedLocationDetailView.as_view(), name='auth-location-followed-detail'),
    path('locations/recent/', RecentLocationListView.as_view(), name='auth-location-recent'),
    path('locations/guest/', GuestLocationProfileView.as_view(), name='auth-location-guest'),
    path('locations/suggested/', SuggestedNearbyLocationView.as_view(), name='auth-location-suggested'),
]

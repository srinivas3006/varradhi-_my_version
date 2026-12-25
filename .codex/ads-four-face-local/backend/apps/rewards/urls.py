from django.urls import path

from apps.rewards.admin_views import (
    RewardAdminDashboardView,
    RewardAdminPayoutDetailView,
    RewardAdminPayoutListView,
    RewardAdminPayoutMarkPaidView,
    RewardAdminPayoutRejectView,
    RewardAdminSettingView,
    RewardAdminTransactionListView,
    RewardAdminWalletAdjustView,
    RewardAdminWalletDetailView,
    RewardAdminWalletListView,
)
from apps.rewards.views import RewardPayoutDetailView, RewardPayoutListCreateView, RewardTransactionListView, RewardWalletView


urlpatterns = [
    path('wallet/', RewardWalletView.as_view(), name='reward-wallet'),
    path('transactions/', RewardTransactionListView.as_view(), name='reward-transactions'),
    path('payouts/', RewardPayoutListCreateView.as_view(), name='reward-payouts'),
    path('payouts/<uuid:payout_id>/', RewardPayoutDetailView.as_view(), name='reward-payout-detail'),
    path('admin/dashboard/', RewardAdminDashboardView.as_view(), name='reward-admin-dashboard'),
    path('admin/wallets/', RewardAdminWalletListView.as_view(), name='reward-admin-wallets'),
    path('admin/wallets/<uuid:user_id>/', RewardAdminWalletDetailView.as_view(), name='reward-admin-wallet-detail'),
    path('admin/wallets/<uuid:user_id>/adjust/', RewardAdminWalletAdjustView.as_view(), name='reward-admin-wallet-adjust'),
    path('admin/transactions/', RewardAdminTransactionListView.as_view(), name='reward-admin-transactions'),
    path('admin/payouts/', RewardAdminPayoutListView.as_view(), name='reward-admin-payouts'),
    path('admin/payouts/<uuid:payout_id>/', RewardAdminPayoutDetailView.as_view(), name='reward-admin-payout-detail'),
    path('admin/payouts/<uuid:payout_id>/mark-paid/', RewardAdminPayoutMarkPaidView.as_view(), name='reward-admin-payout-mark-paid'),
    path('admin/payouts/<uuid:payout_id>/reject/', RewardAdminPayoutRejectView.as_view(), name='reward-admin-payout-reject'),
    path('admin/settings/', RewardAdminSettingView.as_view(), name='reward-admin-settings'),
]

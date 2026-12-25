from django.urls import path
from drf_spectacular.utils import extend_schema

from apps.rewards.admin_views import (
    RewardAdminDashboardView as BaseRewardAdminDashboardView,
    RewardAdminPayoutDetailView as BaseRewardAdminPayoutDetailView,
    RewardAdminPayoutListView as BaseRewardAdminPayoutListView,
    RewardAdminPayoutMarkPaidView as BaseRewardAdminPayoutMarkPaidView,
    RewardAdminPayoutRejectView as BaseRewardAdminPayoutRejectView,
    RewardAdminSettingView as BaseRewardAdminSettingView,
    RewardAdminTransactionListView as BaseRewardAdminTransactionListView,
    RewardAdminWalletAdjustView as BaseRewardAdminWalletAdjustView,
    RewardAdminWalletDetailView as BaseRewardAdminWalletDetailView,
    RewardAdminWalletListView as BaseRewardAdminWalletListView,
)


class RewardAdminDashboardView(BaseRewardAdminDashboardView):
    @extend_schema(exclude=True)
    def get(self, request):
        return super().get(request)


class RewardAdminWalletListView(BaseRewardAdminWalletListView):
    @extend_schema(exclude=True)
    def get(self, request):
        return super().get(request)


class RewardAdminWalletDetailView(BaseRewardAdminWalletDetailView):
    @extend_schema(exclude=True)
    def get(self, request, user_id):
        return super().get(request, user_id)


class RewardAdminWalletAdjustView(BaseRewardAdminWalletAdjustView):
    @extend_schema(exclude=True)
    def post(self, request, user_id):
        return super().post(request, user_id)


class RewardAdminTransactionListView(BaseRewardAdminTransactionListView):
    @extend_schema(exclude=True)
    def get(self, request):
        return super().get(request)


class RewardAdminPayoutListView(BaseRewardAdminPayoutListView):
    @extend_schema(exclude=True)
    def get(self, request):
        return super().get(request)


class RewardAdminPayoutDetailView(BaseRewardAdminPayoutDetailView):
    @extend_schema(exclude=True)
    def get(self, request, payout_id):
        return super().get(request, payout_id)


class RewardAdminPayoutMarkPaidView(BaseRewardAdminPayoutMarkPaidView):
    @extend_schema(exclude=True)
    def post(self, request, payout_id):
        return super().post(request, payout_id)


class RewardAdminPayoutRejectView(BaseRewardAdminPayoutRejectView):
    @extend_schema(exclude=True)
    def post(self, request, payout_id):
        return super().post(request, payout_id)


class RewardAdminSettingView(BaseRewardAdminSettingView):
    @extend_schema(exclude=True)
    def get(self, request):
        return super().get(request)

    @extend_schema(exclude=True)
    def patch(self, request):
        return super().patch(request)


urlpatterns = [
    path('dashboard/', RewardAdminDashboardView.as_view(), name='admin-reward-dashboard'),
    path('wallets/', RewardAdminWalletListView.as_view(), name='admin-reward-wallets'),
    path('wallets/<uuid:user_id>/', RewardAdminWalletDetailView.as_view(), name='admin-reward-wallet-detail'),
    path('wallets/<uuid:user_id>/adjust/', RewardAdminWalletAdjustView.as_view(), name='admin-reward-wallet-adjust'),
    path('transactions/', RewardAdminTransactionListView.as_view(), name='admin-reward-transactions'),
    path('payouts/', RewardAdminPayoutListView.as_view(), name='admin-reward-payouts'),
    path('payouts/<uuid:payout_id>/', RewardAdminPayoutDetailView.as_view(), name='admin-reward-payout-detail'),
    path('payouts/<uuid:payout_id>/mark-paid/', RewardAdminPayoutMarkPaidView.as_view(), name='admin-reward-payout-mark-paid'),
    path('payouts/<uuid:payout_id>/reject/', RewardAdminPayoutRejectView.as_view(), name='admin-reward-payout-reject'),
    path('settings/', RewardAdminSettingView.as_view(), name='admin-reward-settings'),
]

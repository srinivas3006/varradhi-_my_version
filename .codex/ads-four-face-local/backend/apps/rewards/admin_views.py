from django.contrib.auth import get_user_model
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser
from apps.rewards.models import RewardPayoutRequest, RewardSetting, RewardTransaction, RewardWallet
from apps.rewards.serializers import (
    RewardAdminAdjustmentSerializer,
    RewardDashboardSerializer,
    RewardPayoutAdminSerializer,
    RewardPayoutMarkPaidSerializer,
    RewardPayoutRejectSerializer,
    RewardSettingSerializer,
    RewardTransactionAdminSerializer,
    RewardWalletAdminSerializer,
    RewardWalletDetailAdminSerializer,
)
from apps.rewards.services import RewardService


class RewardAdminDashboardView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_dashboard_retrieve',
        summary='Get rewards admin dashboard',
        tags=['Rewards Admin'],
        responses={200: object_envelope_serializer('RewardAdminDashboardEnvelope', RewardDashboardSerializer)},
    )
    def get(self, request):
        return Response(RewardDashboardSerializer(RewardService.dashboard()).data)


class RewardAdminWalletListView(APIView):
    permission_classes = [IsAdminUser]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id='api_v1_rewards_admin_wallets_list',
        summary='List reward wallets',
        tags=['Rewards Admin'],
        parameters=[
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('q', str, required=False, description='Search email or full name.'),
            OpenApiParameter('has_balance', bool, required=False),
        ],
        responses={200: list_envelope_serializer('RewardAdminWalletListEnvelope', RewardWalletAdminSerializer)},
    )
    def get(self, request):
        queryset = RewardWallet.objects.select_related('user').all().order_by('-updated_at', '-user_id')
        user_id = request.query_params.get('user') or request.query_params.get('user_id')
        q = request.query_params.get('q') or request.query_params.get('mobile') or request.query_params.get('email')
        has_balance = request.query_params.get('has_balance')
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        if q:
            queryset = queryset.filter(Q(user__email__icontains=q) | Q(user__full_name__icontains=q))
        if str(has_balance).lower() == 'true':
            queryset = queryset.filter(Q(available_coins__gt=0) | Q(locked_coins__gt=0) | Q(redeemed_coins__gt=0))
        paginator = self.pagination_class()
        paginator.ordering = ('-updated_at', '-user_id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(RewardWalletAdminSerializer(page, many=True).data)


class RewardAdminWalletDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_wallets_retrieve',
        summary='Get reward wallet detail',
        tags=['Rewards Admin'],
        responses={200: object_envelope_serializer('RewardAdminWalletDetailEnvelope', RewardWalletDetailAdminSerializer)},
    )
    def get(self, request, user_id):
        wallet = self._wallet(user_id)
        recent = RewardTransaction.objects.filter(user_id=user_id).select_related('created_by')[:10]
        payouts = RewardPayoutRequest.objects.filter(user_id=user_id)
        data = {
            'wallet': RewardWalletAdminSerializer(wallet).data,
            'recent_transactions': RewardTransactionAdminSerializer(recent, many=True).data,
            'payout_summary': {
                'pending_count': payouts.filter(status=RewardPayoutRequest.Status.PENDING).count(),
                'paid_count': payouts.filter(status=RewardPayoutRequest.Status.PAID).count(),
                'rejected_count': payouts.filter(status=RewardPayoutRequest.Status.REJECTED).count(),
            },
        }
        return Response(data)

    @staticmethod
    def _wallet(user_id):
        try:
            user = get_user_model().objects.get(id=user_id)
        except get_user_model().DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('User not found.')
        return RewardService.get_or_create_wallet(user)


class RewardAdminWalletAdjustView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_wallets_adjust',
        summary='Apply admin wallet adjustment',
        tags=['Rewards Admin'],
        request=RewardAdminAdjustmentSerializer,
        responses={201: RewardTransactionAdminSerializer},
    )
    def post(self, request, user_id):
        serializer = RewardAdminAdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = get_user_model().objects.get(id=user_id)
        except get_user_model().DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('User not found.')
        tx = RewardService.admin_adjust_wallet(
            user=user,
            coins=serializer.validated_data['coins'],
            reason=serializer.validated_data['reason'],
            admin_user=request.user,
        )
        return Response(RewardTransactionAdminSerializer(tx).data, status=status.HTTP_201_CREATED)


class RewardAdminTransactionListView(APIView):
    permission_classes = [IsAdminUser]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id='api_v1_rewards_admin_transactions_list',
        summary='List reward transactions for admin',
        tags=['Rewards Admin'],
        parameters=[
            OpenApiParameter('user_id', str, required=False),
            OpenApiParameter('transaction_type', str, required=False),
            OpenApiParameter('date_from', str, required=False),
            OpenApiParameter('date_to', str, required=False),
        ],
        responses={200: list_envelope_serializer('RewardAdminTransactionListEnvelope', RewardTransactionAdminSerializer)},
    )
    def get(self, request):
        queryset = RewardTransaction.objects.select_related('user', 'created_by').all().order_by('-created_at', '-id')
        if request.query_params.get('user_id'):
            queryset = queryset.filter(user_id=request.query_params['user_id'])
        if request.query_params.get('transaction_type'):
            queryset = queryset.filter(transaction_type=request.query_params['transaction_type'])
        if request.query_params.get('date_from'):
            queryset = queryset.filter(created_at__gte=request.query_params['date_from'])
        if request.query_params.get('date_to'):
            queryset = queryset.filter(created_at__lte=request.query_params['date_to'])
        paginator = self.pagination_class()
        paginator.ordering = ('-created_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(RewardTransactionAdminSerializer(page, many=True).data)


class RewardAdminPayoutListView(APIView):
    permission_classes = [IsAdminUser]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id='api_v1_rewards_admin_payouts_list',
        summary='List reward payout requests',
        tags=['Rewards Admin'],
        parameters=[
            OpenApiParameter('status', str, required=False),
            OpenApiParameter('payout_method', str, required=False),
            OpenApiParameter('user_id', str, required=False),
            OpenApiParameter('date_from', str, required=False),
            OpenApiParameter('date_to', str, required=False),
        ],
        responses={200: list_envelope_serializer('RewardAdminPayoutListEnvelope', RewardPayoutAdminSerializer)},
    )
    def get(self, request):
        queryset = RewardPayoutRequest.objects.select_related('user', 'processed_by').all().order_by('-requested_at', '-id')
        for param, field in [('status', 'status'), ('payout_method', 'payout_method'), ('user_id', 'user_id')]:
            if request.query_params.get(param):
                queryset = queryset.filter(**{field: request.query_params[param]})
        if request.query_params.get('date_from'):
            queryset = queryset.filter(requested_at__gte=request.query_params['date_from'])
        if request.query_params.get('date_to'):
            queryset = queryset.filter(requested_at__lte=request.query_params['date_to'])
        paginator = self.pagination_class()
        paginator.ordering = ('-requested_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(RewardPayoutAdminSerializer(page, many=True).data)


class RewardAdminPayoutDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_payouts_retrieve',
        summary='Get reward payout request detail',
        tags=['Rewards Admin'],
        responses={200: object_envelope_serializer('RewardAdminPayoutDetailEnvelope', RewardPayoutAdminSerializer)},
    )
    def get(self, request, payout_id):
        return Response(RewardPayoutAdminSerializer(self._payout(payout_id)).data)

    @staticmethod
    def _payout(payout_id):
        try:
            return RewardPayoutRequest.objects.select_related('user', 'processed_by').get(id=payout_id)
        except RewardPayoutRequest.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Payout request not found.')


class RewardAdminPayoutMarkPaidView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_payouts_mark_paid',
        summary='Mark payout paid',
        tags=['Rewards Admin'],
        request=RewardPayoutMarkPaidSerializer,
        responses={200: object_envelope_serializer('RewardAdminPayoutPaidEnvelope', RewardPayoutAdminSerializer)},
    )
    def post(self, request, payout_id):
        serializer = RewardPayoutMarkPaidSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payout = RewardAdminPayoutDetailView._payout(payout_id)
        payout = RewardService.mark_payout_paid(
            payout,
            admin_user=request.user,
            payment_reference=serializer.validated_data['payment_reference'],
            notes=serializer.validated_data.get('admin_notes', ''),
        )
        return Response(RewardPayoutAdminSerializer(payout).data)


class RewardAdminPayoutRejectView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_payouts_reject',
        summary='Reject payout request',
        tags=['Rewards Admin'],
        request=RewardPayoutRejectSerializer,
        responses={200: object_envelope_serializer('RewardAdminPayoutRejectedEnvelope', RewardPayoutAdminSerializer)},
    )
    def post(self, request, payout_id):
        serializer = RewardPayoutRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payout = RewardAdminPayoutDetailView._payout(payout_id)
        payout = RewardService.reject_payout(payout, admin_user=request.user, notes=serializer.validated_data.get('admin_notes', ''))
        return Response(RewardPayoutAdminSerializer(payout).data)


class RewardAdminSettingView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_rewards_admin_settings_retrieve',
        summary='Get active reward settings',
        tags=['Rewards Admin'],
        responses={200: object_envelope_serializer('RewardSettingGetEnvelope', RewardSettingSerializer)},
    )
    def get(self, request):
        setting = RewardService.get_active_reward_setting()
        return Response(RewardSettingSerializer(setting).data)

    @extend_schema(
        operation_id='api_v1_rewards_admin_settings_partial_update',
        summary='Update active reward settings',
        tags=['Rewards Admin'],
        request=RewardSettingSerializer,
        responses={200: object_envelope_serializer('RewardSettingPatchEnvelope', RewardSettingSerializer)},
    )
    def patch(self, request):
        setting = RewardService.get_active_reward_setting()
        serializer = RewardSettingSerializer(setting, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        setting = serializer.save()
        return Response(RewardSettingSerializer(setting).data)

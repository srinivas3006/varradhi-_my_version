from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.rewards.models import RewardPayoutRequest, RewardTransaction
from apps.rewards.serializers import (
    RewardPayoutCreateSerializer,
    RewardPayoutRequestSerializer,
    RewardTransactionSerializer,
    RewardWalletSummarySerializer,
)
from apps.rewards.services import RewardService


class RewardWalletView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_rewards_wallet_retrieve',
        summary='Get reward wallet summary',
        tags=['Rewards'],
        responses={200: object_envelope_serializer('RewardWalletEnvelope', RewardWalletSummarySerializer)},
    )
    def get(self, request):
        return Response(RewardWalletSummarySerializer(RewardService.wallet_summary(request.user)).data)


class RewardTransactionListView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id='api_v1_rewards_transactions_list',
        summary='List my reward transactions',
        tags=['Rewards'],
        parameters=[
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('RewardTransactionListEnvelope', RewardTransactionSerializer)},
    )
    def get(self, request):
        queryset = RewardTransaction.objects.filter(user=request.user).order_by('-created_at', '-id')
        paginator = self.pagination_class()
        paginator.ordering = ('-created_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(RewardTransactionSerializer(page, many=True).data)


class RewardPayoutListCreateView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id='api_v1_rewards_payouts_list',
        summary='List my payout requests',
        tags=['Rewards'],
        parameters=[
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('RewardPayoutListEnvelope', RewardPayoutRequestSerializer)},
    )
    def get(self, request):
        queryset = RewardPayoutRequest.objects.filter(user=request.user).order_by('-requested_at', '-id')
        paginator = self.pagination_class()
        paginator.ordering = ('-requested_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(RewardPayoutRequestSerializer(page, many=True).data)

    @extend_schema(
        operation_id='api_v1_rewards_payouts_create',
        summary='Create payout request',
        tags=['Rewards'],
        request=RewardPayoutCreateSerializer,
        responses={201: object_envelope_serializer('RewardPayoutEnvelope', RewardPayoutRequestSerializer)},
        examples=[
            OpenApiExample(
                'Create payout request',
                value={
                    'coins_requested': 5,
                    'payout_method': 'PHONEPE',
                    'payout_mobile': '9876543210',
                    'payout_upi_id': 'user@upi',
                    'user_notes': 'Please send to PhonePe',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = RewardPayoutCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        payout = serializer.save()
        return Response(RewardPayoutRequestSerializer(payout).data, status=status.HTTP_201_CREATED)


class RewardPayoutDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_rewards_payouts_retrieve',
        summary='Get my payout request detail',
        tags=['Rewards'],
        responses={200: object_envelope_serializer('RewardPayoutDetailEnvelope', RewardPayoutRequestSerializer)},
    )
    def get(self, request, payout_id):
        try:
            payout = RewardPayoutRequest.objects.get(id=payout_id, user=request.user)
        except RewardPayoutRequest.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Payout request not found.')
        return Response(RewardPayoutRequestSerializer(payout).data)

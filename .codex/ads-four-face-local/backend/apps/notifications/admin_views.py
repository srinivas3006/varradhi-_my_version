from django.db import transaction
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema, inline_serializer

from apps.accounts.models import DeviceSession
from apps.core.openapi import envelope_serializer, list_envelope_serializer, object_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser
from apps.notifications.models import Notification, NotificationLog, NotificationPreference, NotificationSubscription, UserNotification
from apps.notifications.serializers import (
    NotificationCreateSerializer,
    NotificationListSerializer,
    NotificationLogAdminSerializer,
    NotificationLogSerializer,
    NotificationPreferenceAdminSerializer,
    NotificationSubscriptionAdminSerializer,
    NotificationTargetPreviewSerializer,
    UserNotificationAdminSerializer,
)
from apps.notifications.services import NotificationService, NotificationTargetingService


class NotificationAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_list',
        tags=['Admin Notifications'],
        parameters=[OpenApiParameter('status', str, required=False)],
        responses={200: list_envelope_serializer('AdminNotificationListEnvelope', NotificationListSerializer)},
    )
    def get(self, request):
        queryset = Notification.objects.select_related('created_by').all().order_by('-created_at', '-id')
        status_param = request.query_params.get('status')
        if status_param:
            queryset = queryset.filter(status=status_param)
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = NotificationListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class NotificationAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_retrieve',
        tags=['Admin Notifications'],
        responses={
            200: envelope_serializer(
                'AdminNotificationDetailEnvelope',
                inline_serializer(
                    name='AdminNotificationDetail',
                    fields={
                        'notification': NotificationListSerializer(),
                        'delivery_logs': NotificationLogSerializer(many=True),
                        'delivery_counts': serializers.DictField(child=serializers.IntegerField()),
                    },
                ),
            )
        },
    )
    def get(self, request, notification_id):
        try:
            notification = Notification.objects.get(id=notification_id)
        except Notification.DoesNotExist:
            return Response({'detail': 'Notification not found.'}, status=status.HTTP_404_NOT_FOUND)
        logs = notification.logs.order_by('-created_at')[:100]
        return Response({
            'notification': NotificationListSerializer(notification).data,
            'delivery_logs': NotificationLogSerializer(logs, many=True).data,
            'delivery_counts': dict(notification.deliveries.values('status').annotate(n=Count('pk')).values_list('status', 'n')),
        })


class NotificationAdminSendView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Notifications'],
        request=NotificationCreateSerializer,
        responses={201: object_envelope_serializer('AdminNotificationSendEnvelope', NotificationListSerializer)},
        examples=[
            OpenApiExample(
                'Admin notification send request',
                value={
                    'title': 'Education update',
                    'body': 'New local education update is available.',
                    'image_url': '',
                    'notification_type': 'local',
                    'deep_link': 'varadhi://category/education',
                    'target_scope': 'category_location',
                    'category_slug': 'education',
                    'state': 'Telangana',
                    'district': 'Suryapet',
                    'city': 'Suryapet',
                    'village': '',
                    'subdistrict': '',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = NotificationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        notification = serializer.save(created_by=request.user)
        if not notification.scheduled_at:
            NotificationService.send_notification(notification)
        return Response(NotificationListSerializer(notification).data, status=status.HTTP_201_CREATED)


class NotificationAdminTargetPreviewView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Notifications'],
        request=NotificationTargetPreviewSerializer,
        responses={
            200: envelope_serializer(
                'AdminNotificationTargetPreviewEnvelope',
                inline_serializer(
                    name='AdminNotificationTargetPreview',
                    fields={'target_count': serializers.IntegerField(allow_null=True)},
                ),
            )
        },
        examples=[
            OpenApiExample(
                'Notification target preview request',
                value={
                    'target_scope': 'category_location',
                    'category_slug': 'education',
                    'state': 'Telangana',
                    'district': 'Suryapet',
                    'city': 'Suryapet',
                    'village': '',
                    'subdistrict': '',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = NotificationTargetPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target_scope = data.get('target_scope', NotificationTargetingService.TARGET_SCOPE_ALL)
        target_type, target_data = NotificationTargetingService.resolve_admin_target(
            target_scope=target_scope,
            category_id=str(data.get('category_id', '') or ''),
            category_slug=data.get('category_slug', ''),
            state_id=str(data.get('state_id', '') or ''),
            district_id=str(data.get('district_id', '') or ''),
            subdistrict_id=str(data.get('subdistrict_id', '') or ''),
            village_id=str(data.get('village_id', '') or ''),
            state=data.get('state', ''),
            district=data.get('district', ''),
            city=data.get('city', ''),
            village=data.get('village', ''),
            subdistrict=data.get('subdistrict', ''),
        )
        target_count = NotificationTargetingService.target_count(
            target_scope=target_scope,
            category_id=str(data.get('category_id', '') or ''),
            category_slug=data.get('category_slug', ''),
            state_id=str(data.get('state_id', '') or ''),
            district_id=str(data.get('district_id', '') or ''),
            subdistrict_id=str(data.get('subdistrict_id', '') or ''),
            village_id=str(data.get('village_id', '') or ''),
            state=data.get('state', ''),
            district=data.get('district', ''),
            city=data.get('city', ''),
            village=data.get('village', ''),
            subdistrict=data.get('subdistrict', ''),
        )
        return Response({
            'target_count': target_count,
            'target_scope': target_scope,
            'target_type': target_type,
            'target_data': target_data,
            'warnings': [] if (target_count is None or target_count > 0) else ['No active target devices/users matched this selection.'],
        })


class NotificationPreferenceAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_preferences_list',
        tags=['Admin Notifications'],
        parameters=[
            OpenApiParameter('user', str, required=False, description='Filter by user UUID.'),
            OpenApiParameter('is_enabled', bool, required=False, description='Filter by enabled state.'),
            OpenApiParameter('enabled', bool, required=False, description='Alias for is_enabled.'),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminNotificationPreferenceListEnvelope', NotificationPreferenceAdminSerializer)},
    )
    def get(self, request):
        queryset = NotificationPreference.objects.select_related('user').all().order_by('-updated_at', '-id')
        user_id = request.query_params.get('user')
        if user_id:
            queryset = queryset.filter(user_id=user_id)

        enabled_param = request.query_params.get('is_enabled')
        if enabled_param is None:
            enabled_param = request.query_params.get('enabled')
        enabled = self._parse_bool(enabled_param)
        if enabled is not None:
            queryset = queryset.filter(enabled=enabled)

        paginator = CursorPagination()
        paginator.ordering = '-updated_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = NotificationPreferenceAdminSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @staticmethod
    def _parse_bool(value):
        if value is None:
            return None
        value = str(value).strip().lower()
        if value in {'true', '1', 'yes'}:
            return True
        if value in {'false', '0', 'no'}:
            return False
        return None


class NotificationSubscriptionAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_subscriptions_list',
        tags=['Admin Notifications'],
        parameters=[
            OpenApiParameter('user', str, required=False, description='Filter by user UUID.'),
            OpenApiParameter('subscription_type', str, required=False, description='location, category, breaking, or live.'),
            OpenApiParameter('is_active', bool, required=False, description='Filter by active state.'),
            OpenApiParameter('target_type', str, required=False, description='state, district, subdistrict, village, category, breaking, live, or location.'),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminNotificationSubscriptionListEnvelope', NotificationSubscriptionAdminSerializer)},
    )
    def get(self, request):
        queryset = self._base_queryset()
        user_id = request.query_params.get('user')
        if user_id:
            queryset = queryset.filter(user_id=user_id)

        subscription_type = request.query_params.get('subscription_type')
        if subscription_type:
            queryset = queryset.filter(subscription_type=subscription_type)

        active = NotificationPreferenceAdminListView._parse_bool(request.query_params.get('is_active'))
        if active is not None:
            queryset = queryset.filter(is_active=active)

        target_type = (request.query_params.get('target_type') or '').strip().lower()
        queryset = self._filter_target_type(queryset, target_type)

        paginator = CursorPagination()
        paginator.ordering = '-updated_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = NotificationSubscriptionAdminSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @staticmethod
    def _base_queryset():
        active_sessions = DeviceSession.objects.filter(is_active=True).only(
            'id',
            'user_id',
            'device_type',
            'is_active',
            'last_used_at',
        )
        return (
            NotificationSubscription.objects
            .select_related('user', 'state', 'district', 'subdistrict', 'village', 'category')
            .prefetch_related(Prefetch('user__device_sessions', queryset=active_sessions))
            .order_by('-updated_at', '-id')
        )

    @staticmethod
    def _filter_target_type(queryset, target_type: str):
        if not target_type:
            return queryset
        if target_type == 'state':
            return queryset.filter(state__isnull=False)
        if target_type == 'district':
            return queryset.filter(district__isnull=False)
        if target_type == 'subdistrict':
            return queryset.filter(subdistrict__isnull=False)
        if target_type == 'village':
            return queryset.filter(village__isnull=False)
        if target_type == 'category':
            return queryset.filter(category__isnull=False)
        if target_type in {
            NotificationSubscription.SubscriptionType.BREAKING,
            NotificationSubscription.SubscriptionType.LIVE,
            NotificationSubscription.SubscriptionType.LOCATION,
        }:
            return queryset.filter(
                subscription_type=target_type,
                state__isnull=True,
                district__isnull=True,
                subdistrict__isnull=True,
                village__isnull=True,
                category__isnull=True,
            )
        return queryset.none()


class NotificationSubscriptionAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_subscriptions_retrieve',
        tags=['Admin Notifications'],
        responses={200: object_envelope_serializer('AdminNotificationSubscriptionDetailEnvelope', NotificationSubscriptionAdminSerializer)},
    )
    def get(self, request, subscription_id):
        subscription = get_object_or_404(
            NotificationSubscriptionAdminListView._base_queryset(),
            id=subscription_id,
        )
        return Response(NotificationSubscriptionAdminSerializer(subscription).data)


class NotificationLogAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_logs_list',
        tags=['Admin Notifications'],
        parameters=[
            OpenApiParameter('notification', str, required=False),
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('status', str, required=False),
            OpenApiParameter('notification_type', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminNotificationLogListEnvelope', NotificationLogAdminSerializer)},
    )
    def get(self, request):
        queryset = (
            NotificationLog.objects
            .select_related('notification', 'device_session', 'device_session__user')
            .order_by('-created_at', '-id')
        )
        queryset = self._apply_filters(queryset, request)
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(NotificationLogAdminSerializer(page, many=True).data)

    @staticmethod
    def _apply_filters(queryset, request):
        params = request.query_params
        if params.get('notification'):
            queryset = queryset.filter(notification_id=params['notification'])
        if params.get('user'):
            queryset = queryset.filter(device_session__user_id=params['user'])
        if params.get('status'):
            queryset = queryset.filter(status=params['status'])
        if params.get('notification_type'):
            queryset = queryset.filter(notification__notification_type=params['notification_type'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])
        return queryset


class UserNotificationAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_user_notifications_list',
        tags=['Admin Notifications'],
        parameters=[
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('notification', str, required=False),
            OpenApiParameter('is_read', bool, required=False),
            OpenApiParameter('notification_type', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminUserNotificationListEnvelope', UserNotificationAdminSerializer)},
    )
    def get(self, request):
        queryset = self._base_queryset()
        params = request.query_params
        if params.get('user'):
            queryset = queryset.filter(user_id=params['user'])
        if params.get('notification'):
            queryset = queryset.filter(notification_id=params['notification'])
        is_read = NotificationPreferenceAdminListView._parse_bool(params.get('is_read'))
        if is_read is not None:
            queryset = queryset.filter(is_read=is_read)
        if params.get('notification_type'):
            queryset = queryset.filter(notification__notification_type=params['notification_type'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(UserNotificationAdminSerializer(page, many=True).data)

    @staticmethod
    def _base_queryset():
        return UserNotification.objects.select_related('user', 'notification').order_by('-created_at', '-id')


class UserNotificationAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_notifications_user_notifications_retrieve',
        tags=['Admin Notifications'],
        responses={200: object_envelope_serializer('AdminUserNotificationDetailEnvelope', UserNotificationAdminSerializer)},
    )
    def get(self, request, user_notification_id):
        user_notification = get_object_or_404(UserNotificationAdminListView._base_queryset(), id=user_notification_id)
        return Response(UserNotificationAdminSerializer(user_notification).data)


class NotificationAdminRetryFailedView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Notifications'], request=None, responses={200: object_envelope_serializer('AdminNotificationRetryEnvelope', NotificationListSerializer)})
    def post(self, request, notification_id):
        try:
            notification = Notification.objects.get(id=notification_id)
        except Notification.DoesNotExist:
            return Response({'detail': 'Notification not found.'}, status=status.HTTP_404_NOT_FOUND)
        if notification.status not in {
            Notification.StatusChoice.FAILED,
            Notification.StatusChoice.PARTIAL,
            Notification.StatusChoice.NO_RECIPIENTS,
        }:
            return Response({'detail': 'Only failed, partially sent, or no-recipient notifications can be retried.'}, status=status.HTTP_400_BAD_REQUEST)
        notification = NotificationService.retry_failed(notification)
        return Response(NotificationListSerializer(notification).data)


class NotificationAdminCancelView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Notifications'],
        request=None,
        responses={200: object_envelope_serializer('AdminNotificationCancelEnvelope', NotificationListSerializer)},
    )
    @transaction.atomic
    def post(self, request, notification_id):
        try:
            notification = Notification.objects.select_for_update().get(id=notification_id)
        except Notification.DoesNotExist:
            return Response({'detail': 'Notification not found.'}, status=status.HTTP_404_NOT_FOUND)
        if notification.status != Notification.StatusChoice.PENDING:
            return Response(
                {'detail': 'Only pending notifications can be cancelled.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        notification.status = Notification.StatusChoice.CANCELLED
        notification.save(update_fields=['status', 'updated_at'])
        return Response(NotificationListSerializer(notification).data)

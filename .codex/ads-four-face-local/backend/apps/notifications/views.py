import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers

from apps.core.permissions import IsAdminUser
from apps.core.pagination import CursorPagination
from apps.core.openapi import envelope_serializer, list_envelope_serializer, object_envelope_serializer
from .models import Notification, NotificationPreference, NotificationSubscription, UserNotification
from .serializers import (
    NotificationCreateSerializer,
    DeviceTokenUpdateSerializer,
    GuestDeviceSessionRegisterSerializer,
    GuestDeviceSessionSerializer,
    NotificationListSerializer,
    NotificationLogSerializer,
    NotificationPreferenceSerializer,
    NotificationSubscriptionCreateSerializer,
    NotificationSubscriptionSerializer,
    UserNotificationSerializer,
)
from .services import NotificationService

logger = logging.getLogger(__name__)


class DeviceTokenUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=['Notifications'], request=DeviceTokenUpdateSerializer, responses={200: object_envelope_serializer('DeviceTokenUpdateEnvelope', GuestDeviceSessionSerializer)})
    def post(self, request):
        from .devices import DeviceRegistrationService
        serializer = DeviceTokenUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        device = DeviceRegistrationService.rotate(request.user, data['session_id'], data['fcm_token'], data.get('installation_secret', ''))
        return Response(GuestDeviceSessionSerializer(device).data)


class GuestDeviceSessionRegisterView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        operation_id='api_v1_notifications_guest_device_register',
        tags=['Notifications'],
        request=GuestDeviceSessionRegisterSerializer,
        responses={201: object_envelope_serializer('GuestDeviceSessionEnvelope', GuestDeviceSessionSerializer)},
        examples=[
            OpenApiExample(
                'Guest device registration',
                value={
                    'device_id': 'guest-device-123',
                    'device_name': 'Pixel 8',
                    'device_type': 'android',
                    'app_version': '1.0.0',
                    'fcm_token': 'real_firebase_fcm_token_value_abcdefghijklmnopqrstuvwxyz',
                    'state': 'Telangana',
                    'district': 'Hyderabad',
                    'subdistrict': 'Khairatabad',
                    'village': 'Khairatabad',
                    'country': 'India',
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = GuestDeviceSessionRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        guest_device = NotificationService.register_guest_device(serializer.validated_data)
        return Response(GuestDeviceSessionSerializer(guest_device).data, status=status.HTTP_201_CREATED)


class NotificationPreferenceView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_preferences_retrieve',
        tags=['Notifications'],
        responses={200: object_envelope_serializer('NotificationPreferenceEnvelope', NotificationPreferenceSerializer)},
    )
    def get(self, request):
        preference, _created = NotificationPreference.objects.get_or_create(user=request.user)
        return Response(NotificationPreferenceSerializer(preference).data)

    @extend_schema(
        operation_id='api_v1_notifications_preferences_update',
        tags=['Notifications'],
        request=NotificationPreferenceSerializer,
        responses={200: object_envelope_serializer('NotificationPreferenceUpdateEnvelope', NotificationPreferenceSerializer)},
    )
    def patch(self, request):
        preference, _created = NotificationPreference.objects.get_or_create(user=request.user)
        serializer = NotificationPreferenceSerializer(preference, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class NotificationSubscriptionListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_subscriptions_list',
        tags=['Notifications'],
        responses={200: list_envelope_serializer('NotificationSubscriptionListEnvelope', NotificationSubscriptionSerializer)},
    )
    def get(self, request):
        queryset = (
            NotificationSubscription.objects
            .filter(user=request.user, is_active=True)
            .select_related('state', 'district', 'subdistrict', 'village', 'category')
            .order_by('-updated_at', '-id')
        )
        paginator = CursorPagination()
        paginator.ordering = '-updated_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = NotificationSubscriptionSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        operation_id='api_v1_notifications_subscriptions_create',
        tags=['Notifications'],
        request=NotificationSubscriptionCreateSerializer,
        responses={201: object_envelope_serializer('NotificationSubscriptionCreateEnvelope', NotificationSubscriptionSerializer)},
        examples=[
            OpenApiExample(
                'Village subscription',
                value={'subscription_type': 'location', 'village_id': '7d589538-2074-45f6-9ffd-a3281272050a'},
                request_only=True,
            ),
            OpenApiExample(
                'Breaking subscription',
                value={'subscription_type': 'breaking'},
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = NotificationSubscriptionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subscription = self._upsert_subscription(request.user, serializer.validated_data)
        return Response(NotificationSubscriptionSerializer(subscription).data, status=status.HTTP_201_CREATED)

    def _upsert_subscription(self, user, data):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from rest_framework.exceptions import ValidationError
        from apps.accounts.location_profile_service import canonical_payload_from_ids
        from apps.categories.models import Category

        subscription_type = data['subscription_type']
        defaults = {
            'is_active': True,
            'state': None,
            'district': None,
            'subdistrict': None,
            'village': None,
            'category': None,
        }
        lookup = {'user': user, 'subscription_type': subscription_type}

        if subscription_type == NotificationSubscription.SubscriptionType.LOCATION:
            try:
                payload = canonical_payload_from_ids(data)
            except DjangoValidationError as exc:
                raise ValidationError(exc.message_dict if hasattr(exc, 'message_dict') else {'location': exc.messages}) from exc
            target_type = payload.most_specific_type
            if not target_type:
                raise ValidationError({'location': 'A valid active location is required.'})
            defaults[target_type] = getattr(payload, target_type)
            lookup[target_type] = getattr(payload, target_type)
        elif subscription_type == NotificationSubscription.SubscriptionType.CATEGORY:
            try:
                category = Category.objects.get(id=data['category_id'], is_active=True)
            except Category.DoesNotExist as exc:
                raise ValidationError({'category_id': 'Category not found or inactive.'}) from exc
            defaults['category'] = category
            lookup['category'] = category

        subscription, _created = NotificationSubscription.objects.update_or_create(
            **lookup,
            defaults=defaults,
        )
        return subscription


class NotificationSubscriptionDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_subscriptions_delete',
        tags=['Notifications'],
        responses={204: None},
    )
    def delete(self, request, subscription_id):
        try:
            subscription = NotificationSubscription.objects.get(id=subscription_id, user=request.user, is_active=True)
        except NotificationSubscription.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound('Subscription not found.')
        subscription.is_active = False
        subscription.save(update_fields=['is_active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class NotificationStatisticsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_statistics',
        tags=['Notifications'],
        responses={
            200: envelope_serializer(
                'NotificationStatisticsEnvelope',
                inline_serializer(
                    name='NotificationStatistics',
                    fields={
                        'unread_count': serializers.IntegerField(),
                        'total_count': serializers.IntegerField(),
                        'read_count': serializers.IntegerField(),
                        'subscription_count': serializers.IntegerField(),
                    },
                ),
            )
        },
    )
    def get(self, request):
        NotificationService.sync_user_inbox(request.user)
        inbox = UserNotification.objects.filter(user=request.user)
        return Response({
            'unread_count': inbox.filter(is_read=False).count(),
            'total_count': inbox.count(),
            'read_count': inbox.filter(is_read=True).count(),
            'subscription_count': NotificationSubscription.objects.filter(user=request.user, is_active=True).count(),
        })


class NotificationSendView(APIView):
    """
    POST /api/v1/notifications/send/
    Admin creates and dispatches a notification.
    If scheduled_at is set → queued for later.
    If no scheduled_at → dispatched immediately via Celery.
    """
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_notifications_send',
        tags=['Notifications'],
        request=NotificationCreateSerializer,
        responses={201: object_envelope_serializer('NotificationSendEnvelope', NotificationListSerializer)},
        examples=[
            OpenApiExample(
                'Category and location notification request',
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

        # Dispatch immediately if not scheduled
        if not notification.scheduled_at:
            NotificationService.send_notification(notification)

        return Response(
            NotificationListSerializer(notification).data,
            status=status.HTTP_201_CREATED,
        )


class NotificationListView(APIView):
    """GET /api/v1/notifications/ — Admin history of all sent notifications."""
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_notifications_list',
        tags=['Notifications'],
        responses={200: list_envelope_serializer('NotificationAdminHistoryEnvelope', NotificationListSerializer)},
    )
    def get(self, request):
        notifications = Notification.objects.select_related('created_by').all()
        paginator = CursorPagination()
        page = paginator.paginate_queryset(notifications, request)
        serializer = NotificationListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class NotificationDetailView(APIView):
    """GET /api/v1/notifications/{id}/ — Delivery report for a notification."""
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_notifications_retrieve',
        tags=['Notifications'],
        responses={
            200: envelope_serializer(
                'NotificationDeliveryReportEnvelope',
                inline_serializer(
                    name='NotificationDeliveryReport',
                    fields={
                        'notification': NotificationListSerializer(),
                        'delivery_logs': NotificationLogSerializer(many=True),
                    },
                ),
            )
        })
    def get(self, request, notification_id):
        try:
            notification = Notification.objects.get(id=notification_id)
        except Notification.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound('Notification not found.')

        logs = notification.logs.order_by('-created_at')[:100]

        return Response({
            'notification': NotificationListSerializer(notification).data,
            'delivery_logs': NotificationLogSerializer(logs, many=True).data,
        })


class UserNotificationInboxView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_inbox_list',
        tags=['Notifications'],
        parameters=[OpenApiParameter('unread', bool, required=False)],
        responses={200: list_envelope_serializer('NotificationInboxEnvelope', UserNotificationSerializer)},
    )
    def get(self, request):
        queryset = NotificationService.get_inbox_queryset(request.user)
        unread = request.query_params.get('unread')
        if unread in {'true', 'false'}:
            queryset = queryset.filter(is_read=(unread == 'false'))
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = UserNotificationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class UserNotificationDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_inbox_retrieve',
        tags=['Notifications'],
        responses={200: object_envelope_serializer('NotificationDetailEnvelope', UserNotificationSerializer)},
    )
    def get(self, request, user_notification_id):
        try:
            item = NotificationService.get_inbox_queryset(request.user).get(id=user_notification_id)
        except Exception:
            from rest_framework.exceptions import NotFound
            raise NotFound('Notification not found.')
        return Response(UserNotificationSerializer(item).data)


class UserNotificationMarkReadView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id='api_v1_notifications_inbox_mark_read',
        tags=['Notifications'],
        request=None,
        responses={200: object_envelope_serializer('NotificationMarkReadEnvelope', UserNotificationSerializer)},
    )
    def post(self, request, user_notification_id):
        item = NotificationService.mark_read(request.user, user_notification_id)
        return Response(UserNotificationSerializer(item).data)


class UserNotificationUnreadCountView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Notifications'],
        responses={
            200: envelope_serializer(
                'NotificationUnreadCountEnvelope',
                inline_serializer(
                    name='NotificationUnreadCountResponse',
                    fields={'unread_count': serializers.IntegerField()},
                ),
            )
        },
    )
    def get(self, request):
        return Response({'unread_count': NotificationService.unread_count(request.user)})

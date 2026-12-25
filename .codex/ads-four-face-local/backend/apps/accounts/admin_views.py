from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.accounts.account_deletion_service import AccountDeletionService
from apps.accounts.models import (
    AccountDeletionRequest,
    AdminUserActionLog,
    DeviceSession,
    PasswordResetAuditLog,
    UserFollowedLocation,
    UserRecentLocation,
)
from apps.accounts.serializers import (
    AdminAccountDeletionRequestSerializer,
    AdminAccountDeletionReviewSerializer,
    AdminDeviceSessionSerializer,
    AdminUserFollowedLocationSerializer,
    AdminUserActionLogSerializer,
    AdminUserActionRequestSerializer,
    AdminUserCreateSerializer,
    AdminUserRecentLocationSerializer,
    AdminUserSerializer,
    AdminUserUpdateSerializer,
    DeviceSessionSerializer,
    PasswordResetAuditLogAdminSerializer,
)
from apps.core.openapi import list_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser


User = get_user_model()


class UserAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('q', str, required=False, description='Search by email or full name.'),
            OpenApiParameter('is_active', bool, required=False),
        ],
        responses={200: AdminUserSerializer(many=True)},
    )
    def get(self, request):
        queryset = User.objects.annotate(
            active_session_count=Count('device_sessions', filter=Q(device_sessions__is_active=True))
        ).order_by('-created_at', '-id')
        search = request.query_params.get('q')
        is_active = request.query_params.get('is_active')

        if search:
            queryset = queryset.filter(Q(email__icontains=search) | Q(full_name__icontains=search))
        if is_active in {'true', 'false'}:
            queryset = queryset.filter(is_active=(is_active == 'true'))

        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = AdminUserSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=['Admin Users'],
        request=AdminUserCreateSerializer,
        responses={201: AdminUserSerializer},
    )
    def post(self, request):
        serializer = AdminUserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        AdminUserActionLog.objects.create(
            user=user,
            performed_by=request.user,
            action=AdminUserActionLog.Action.CREATED,
            metadata={'role': request.data.get('role', 'user')},
        )
        return Response(AdminUserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserAdminActionLogListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('user', OpenApiTypes.UUID, required=False),
            OpenApiParameter('action', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminUserActionLogListEnvelope', AdminUserActionLogSerializer)},
    )
    def get(self, request):
        queryset = AdminUserActionLog.objects.select_related('user', 'performed_by').all()
        if request.query_params.get('user'):
            queryset = queryset.filter(user_id=request.query_params['user'])
        if request.query_params.get('action'):
            queryset = queryset.filter(action=request.query_params['action'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AdminUserActionLogSerializer(page, many=True).data)


class UserAdminGlobalSessionListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_sessions_list',
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('device_type', str, required=False),
            OpenApiParameter('is_active', bool, required=False),
            OpenApiParameter('last_seen_from', str, required=False),
            OpenApiParameter('last_seen_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminDeviceSessionListEnvelope', AdminDeviceSessionSerializer)},
    )
    def get(self, request):
        queryset = DeviceSession.objects.select_related('user').order_by('-last_used_at', '-id')
        params = request.query_params
        if params.get('user'):
            queryset = queryset.filter(user_id=params['user'])
        if params.get('device_type'):
            queryset = queryset.filter(device_type=params['device_type'])
        if params.get('is_active') in {'true', 'false'}:
            queryset = queryset.filter(is_active=(params['is_active'] == 'true'))
        if params.get('last_seen_from'):
            queryset = queryset.filter(last_used_at__gte=params['last_seen_from'])
        if params.get('last_seen_to'):
            queryset = queryset.filter(last_used_at__lte=params['last_seen_to'])
        paginator = CursorPagination()
        paginator.ordering = '-last_used_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AdminDeviceSessionSerializer(page, many=True).data)


class PasswordResetAuditAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_password_reset_audits_list',
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('email', str, required=False),
            OpenApiParameter('action', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminPasswordResetAuditListEnvelope', PasswordResetAuditLogAdminSerializer)},
    )
    def get(self, request):
        queryset = PasswordResetAuditLog.objects.select_related('user').order_by('-created_at', '-id')
        params = request.query_params
        if params.get('user'):
            queryset = queryset.filter(user_id=params['user'])
        if params.get('email'):
            queryset = queryset.filter(email__icontains=params['email'])
        if params.get('action'):
            queryset = queryset.filter(action=params['action'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(PasswordResetAuditLogAdminSerializer(page, many=True).data)


class UserAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    def get_user(self, user_id):
        try:
            return User.objects.annotate(
                active_session_count=Count('device_sessions', filter=Q(device_sessions__is_active=True))
            ).get(id=user_id)
        except User.DoesNotExist:
            return None

    @extend_schema(tags=['Admin Users'], responses={200: AdminUserSerializer})
    def get(self, request, user_id):
        user = self.get_user(user_id)
        if not user:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(AdminUserSerializer(user).data)

    @extend_schema(tags=['Admin Users'], request=AdminUserUpdateSerializer, responses={200: AdminUserSerializer})
    def patch(self, request, user_id):
        user = self.get_user(user_id)
        if not user:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        if user.id == request.user.id and any(
            field in request.data and request.data.get(field) is False
            for field in ('is_active', 'is_admin', 'is_staff')
        ):
            return Response({'detail': 'Admins cannot remove their own active admin access.'}, status=status.HTTP_400_BAD_REQUEST)
        serializer = AdminUserUpdateSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        user = User.objects.annotate(active_session_count=Count('device_sessions', filter=Q(device_sessions__is_active=True))).get(id=user.id)
        return Response(AdminUserSerializer(user).data)


class UserAdminActivateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Users'], request=AdminUserActionRequestSerializer, responses={200: AdminUserSerializer})
    def post(self, request, user_id):
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        payload = AdminUserActionRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        user.is_active = True
        user.save(update_fields=['is_active', 'updated_at'])
        AdminUserActionLog.objects.create(
            user=user, performed_by=request.user, action=AdminUserActionLog.Action.ACTIVATED,
            notes=payload.validated_data['notes'],
        )
        return Response(AdminUserSerializer(user).data)


class UserAdminDeactivateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Users'], request=AdminUserActionRequestSerializer, responses={200: AdminUserSerializer})
    def post(self, request, user_id):
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        if user.id == request.user.id:
            return Response({'detail': 'Admins cannot deactivate their own account.'}, status=status.HTTP_400_BAD_REQUEST)
        payload = AdminUserActionRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        user.is_active = False
        user.save(update_fields=['is_active', 'updated_at'])
        AdminUserActionLog.objects.create(
            user=user, performed_by=request.user, action=AdminUserActionLog.Action.DEACTIVATED,
            notes=payload.validated_data['notes'],
        )
        return Response(AdminUserSerializer(user).data)


class UserAdminSessionListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_user_sessions_list',
        tags=['Admin Users'],
        responses={200: DeviceSessionSerializer(many=True)},
    )
    def get(self, request, user_id):
        if not User.objects.filter(id=user_id).exists():
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        sessions = DeviceSession.objects.filter(user_id=user_id).order_by('-last_used_at')
        return Response(DeviceSessionSerializer(sessions, many=True).data)


class UserAdminFollowedLocationListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_followed_locations_list',
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('is_active', bool, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminUserFollowedLocationListEnvelope', AdminUserFollowedLocationSerializer)},
    )
    def get(self, request, user_id):
        if not User.objects.filter(id=user_id).exists():
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        queryset = (
            UserFollowedLocation.objects
            .select_related('user', 'state', 'district', 'subdistrict', 'village')
            .filter(user_id=user_id)
            .order_by('-updated_at', '-id')
        )
        active = request.query_params.get('is_active')
        if active in {'true', 'false'}:
            queryset = queryset.filter(is_active=(active == 'true'))
        paginator = CursorPagination()
        paginator.ordering = '-updated_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AdminUserFollowedLocationSerializer(page, many=True).data)


class UserAdminRecentLocationListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_recent_locations_list',
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminUserRecentLocationListEnvelope', AdminUserRecentLocationSerializer)},
    )
    def get(self, request, user_id):
        if not User.objects.filter(id=user_id).exists():
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        queryset = (
            UserRecentLocation.objects
            .select_related('user', 'state', 'district', 'subdistrict', 'village')
            .filter(user_id=user_id)
            .order_by('-used_at', '-id')
        )
        paginator = CursorPagination()
        paginator.ordering = '-used_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AdminUserRecentLocationSerializer(page, many=True).data)


class UserAdminSessionRevokeView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Users'], request=None, responses={200: DeviceSessionSerializer})
    def post(self, request, user_id, session_id):
        try:
            session = DeviceSession.objects.get(id=session_id, user_id=user_id)
        except DeviceSession.DoesNotExist:
            return Response({'detail': 'Session not found.'}, status=status.HTTP_404_NOT_FOUND)
        session.is_active = False
        session.save(update_fields=['is_active', 'updated_at'])
        return Response(DeviceSessionSerializer(session).data)


class UserAdminForceLogoutView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Users'], request=AdminUserActionRequestSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request, user_id):
        user = User.objects.filter(id=user_id).first()
        if not user:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        payload = AdminUserActionRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        updated = DeviceSession.objects.filter(user_id=user_id, is_active=True).update(is_active=False)
        AdminUserActionLog.objects.create(
            user=user, performed_by=request.user, action=AdminUserActionLog.Action.FORCE_LOGOUT,
            notes=payload.validated_data['notes'], metadata={'revoked_sessions': updated},
        )
        return Response({'revoked_sessions': updated})


class AccountDeletionRequestAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_deletion_requests_list',
        tags=['Admin Users'],
        parameters=[
            OpenApiParameter('status', str, required=False, description='pending | approved | rejected | cancelled'),
            OpenApiParameter('q', str, required=False, description='Search by email or name snapshot.'),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer(
            'AdminAccountDeletionRequestListEnvelope', AdminAccountDeletionRequestSerializer
        )},
    )
    def get(self, request):
        queryset = (
            AccountDeletionRequest.objects
            .select_related('user', 'reviewed_by')
            .order_by('-created_at', '-id')
        )
        params = request.query_params
        if params.get('status'):
            queryset = queryset.filter(status=params['status'])
        if params.get('q'):
            queryset = queryset.filter(
                Q(user_email__icontains=params['q']) | Q(user_full_name__icontains=params['q'])
            )
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            AdminAccountDeletionRequestSerializer(page, many=True).data
        )


class AccountDeletionRequestAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_deletion_requests_detail',
        tags=['Admin Users'],
        responses={200: AdminAccountDeletionRequestSerializer},
    )
    def get(self, request, request_id):
        deletion_request = (
            AccountDeletionRequest.objects
            .select_related('user', 'reviewed_by')
            .filter(id=request_id)
            .first()
        )
        if not deletion_request:
            return Response({'detail': 'Deletion request not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(AdminAccountDeletionRequestSerializer(deletion_request).data)


class AccountDeletionRequestAdminApproveView(APIView):
    """Approves the request AND deletes the account in one reviewed step."""
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_deletion_requests_approve',
        tags=['Admin Users'],
        request=AdminAccountDeletionReviewSerializer,
        responses={200: AdminAccountDeletionRequestSerializer},
    )
    def post(self, request, request_id):
        deletion_request = (
            AccountDeletionRequest.objects.select_related('user').filter(id=request_id).first()
        )
        if not deletion_request:
            return Response({'detail': 'Deletion request not found.'}, status=status.HTTP_404_NOT_FOUND)

        serializer = AdminAccountDeletionReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        deletion_request = AccountDeletionService.approve_and_delete(
            deletion_request=deletion_request,
            admin_user=request.user,
            admin_notes=serializer.validated_data.get('admin_notes', ''),
        )
        return Response(AdminAccountDeletionRequestSerializer(deletion_request).data)


class AccountDeletionRequestAdminRejectView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_users_deletion_requests_reject',
        tags=['Admin Users'],
        request=AdminAccountDeletionReviewSerializer,
        responses={200: AdminAccountDeletionRequestSerializer},
    )
    def post(self, request, request_id):
        deletion_request = (
            AccountDeletionRequest.objects.select_related('user').filter(id=request_id).first()
        )
        if not deletion_request:
            return Response({'detail': 'Deletion request not found.'}, status=status.HTTP_404_NOT_FOUND)

        serializer = AdminAccountDeletionReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        deletion_request = AccountDeletionService.reject(
            deletion_request=deletion_request,
            admin_user=request.user,
            admin_notes=serializer.validated_data.get('admin_notes', ''),
        )
        return Response(AdminAccountDeletionRequestSerializer(deletion_request).data)

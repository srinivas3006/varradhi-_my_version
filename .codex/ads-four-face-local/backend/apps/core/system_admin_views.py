import io

from django.core.checks import run_checks
from django.core.management import call_command
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema

from apps.core.management.commands.readiness_check import Command as ReadinessCommand
from apps.core.permissions import IsAdminUser
from apps.core.models import RetentionPolicy
from apps.core.serializers import RetentionPolicyAdminSerializer
from apps.core.views import SystemHealthView


class AdminSystemHealthView(SystemHealthView):
    permission_classes = [IsAdminUser]
    authentication_classes = APIView.authentication_classes


class AdminSystemReadinessView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin System'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Admin readiness check results.')},
    )
    def get(self, request):
        command = ReadinessCommand()
        results = [
            *command._system_checks(),
            command._database_check(),
            command._cache_check(),
            command._celery_check(),
            command._storage_check(),
            command._youtube_check(),
        ]
        overall = command._overall_status(results, fail_on_warn=False)
        return Response({
            'status': overall,
            'checks': [result.__dict__ for result in results],
        })


class AdminSystemReleaseAuditView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin System'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Admin release audit checks and migration preview.')},
    )
    def get(self, request):
        check_messages = run_checks()
        migration_output = io.StringIO()
        migration_status = 'unknown'
        try:
            call_command('showmigrations', '--plan', stdout=migration_output)
            migration_status = 'available'
        except Exception as exc:
            migration_output.write(str(exc))
            migration_status = 'error'
        return Response({
            'system_checks': [
                {
                    'id': message.id,
                    'level': getattr(message, 'level_tag', str(getattr(message, 'level', ''))),
                    'message': message.msg,
                }
                for message in check_messages
            ],
            'migrations': {
                'status': migration_status,
                'plan_preview': migration_output.getvalue().splitlines()[:50],
            },
            'readiness_endpoint': '/admin/api/system/readiness/',
        })


class AdminRetentionPolicyListCreateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin System'], responses={200: RetentionPolicyAdminSerializer(many=True)})
    def get(self, request):
        queryset = RetentionPolicy.objects.all().order_by('-active', '-updated_at')
        serializer = RetentionPolicyAdminSerializer(queryset, many=True)
        return Response(serializer.data)

    @extend_schema(tags=['Admin System'], request=RetentionPolicyAdminSerializer, responses={201: RetentionPolicyAdminSerializer})
    def post(self, request):
        serializer = RetentionPolicyAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy = serializer.save()
        return Response(RetentionPolicyAdminSerializer(policy).data, status=status.HTTP_201_CREATED)


class AdminRetentionPolicyDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin System'], responses={200: RetentionPolicyAdminSerializer})
    def get(self, request, policy_id):
        policy = get_object_or_404(RetentionPolicy, id=policy_id)
        return Response(RetentionPolicyAdminSerializer(policy).data)

    @extend_schema(tags=['Admin System'], request=RetentionPolicyAdminSerializer, responses={200: RetentionPolicyAdminSerializer})
    def patch(self, request, policy_id):
        policy = get_object_or_404(RetentionPolicy, id=policy_id)
        serializer = RetentionPolicyAdminSerializer(policy, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        policy = serializer.save()
        return Response(RetentionPolicyAdminSerializer(policy).data)

    @extend_schema(tags=['Admin System'], responses={204: None})
    def delete(self, request, policy_id):
        policy = get_object_or_404(RetentionPolicy, id=policy_id)
        policy.active = False
        policy.save(update_fields=['active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)

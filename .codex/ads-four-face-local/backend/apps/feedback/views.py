from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser
from apps.core.utils.logging import structured_log
from .models import Feedback
from .serializers import (
    FeedbackAdminSerializer, FeedbackAdminUpdateSerializer, FeedbackCreateSerializer,
    FeedbackFilterSerializer, FeedbackPublicSerializer, FeedbackStatisticsSerializer,
)
from .throttles import FeedbackActorThrottle, FeedbackIPThrottle


class FeedbackCreateView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [FeedbackIPThrottle, FeedbackActorThrottle]

    @extend_schema(tags=['Feedback'], request=FeedbackCreateSerializer,
                   responses={201: object_envelope_serializer('FeedbackCreated', FeedbackPublicSerializer)})
    def post(self, request):
        serializer = FeedbackCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        item = serializer.save(user=request.user if request.user.is_authenticated else None)
        return Response(FeedbackPublicSerializer(item).data, status=201)


def filtered_feedback(request):
    serializer = FeedbackFilterSerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    filters = serializer.validated_data
    queryset = Feedback.objects.select_related('user', 'resolved_by').all()
    for name in ('status', 'type', 'user_id', 'device_id'):
        if name in filters:
            queryset = queryset.filter(**{name: filters[name]})
    if 'date_from' in filters:
        queryset = queryset.filter(created_at__date__gte=filters['date_from'])
    if 'date_to' in filters:
        queryset = queryset.filter(created_at__date__lte=filters['date_to'])
    if search := filters.get('search'):
        queryset = queryset.filter(
            Q(subject__icontains=search) | Q(message__icontains=search) |
            Q(user__email__icontains=search) | Q(user__ugc_profile__verified_mobile__icontains=search) |
            Q(device_id__icontains=search) | Q(content_id__icontains=search)
        )
    return queryset


class FeedbackAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Feedback'], parameters=[FeedbackFilterSerializer],
                   responses={200: list_envelope_serializer('FeedbackAdminList', FeedbackAdminSerializer)})
    def get(self, request):
        queryset = filtered_feedback(request)
        paginator = CursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(FeedbackAdminSerializer(page, many=True).data)


class FeedbackAdminStatisticsView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Feedback'], parameters=[FeedbackFilterSerializer],
                   responses={200: object_envelope_serializer('FeedbackStatistics', FeedbackStatisticsSerializer)})
    def get(self, request):
        counts = dict(filtered_feedback(request).order_by().values('status').annotate(
            count=Count('id')).values_list('status', 'count'))
        return Response({'total': sum(counts.values()),
                         'statuses': {value: counts.get(value, 0) for value in Feedback.Status.values}})


class FeedbackAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Feedback'],
                   responses={200: object_envelope_serializer('FeedbackAdminDetail', FeedbackAdminSerializer)})
    def get(self, request, feedback_id):
        item = get_object_or_404(Feedback.objects.select_related('user', 'resolved_by'), pk=feedback_id)
        return Response(FeedbackAdminSerializer(item).data)

    @extend_schema(tags=['Admin Feedback'], request=FeedbackAdminUpdateSerializer,
                   responses={200: object_envelope_serializer('FeedbackAdminUpdated', FeedbackAdminSerializer)})
    @transaction.atomic
    def patch(self, request, feedback_id):
        item = get_object_or_404(Feedback.objects.select_for_update(), pk=feedback_id)
        serializer = FeedbackAdminUpdateSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        previous_status = item.status
        next_status = serializer.validated_data.get('status', item.status)
        resolution = {}
        if next_status != item.status:
            terminal = next_status in {Feedback.Status.RESOLVED, Feedback.Status.CLOSED, Feedback.Status.REJECTED}
            resolution = {'resolved_by': request.user if terminal else None,
                          'resolved_at': timezone.now() if terminal else None}
        item = serializer.save(**resolution)
        structured_log('info', 'feedback_updated', feedback_id=str(item.pk),
                       actor_id=str(request.user.pk), previous_status=previous_status, status=item.status)
        return Response(FeedbackAdminSerializer(item).data)

    @extend_schema(tags=['Admin Feedback'], responses={204: None})
    def delete(self, request, feedback_id):
        item = get_object_or_404(Feedback, pk=feedback_id)
        item.delete()
        structured_log('info', 'feedback_deleted', feedback_id=str(feedback_id), actor_id=str(request.user.pk))
        return Response(status=204)

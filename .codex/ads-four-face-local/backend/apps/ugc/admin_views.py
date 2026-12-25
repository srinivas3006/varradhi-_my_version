from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, extend_schema, inline_serializer
from rest_framework import serializers

from apps.core.permissions import IsUGCAdmin
from apps.ugc.models import ModerationLog, OTPDelivery, SubmissionReport, UGCUserProfile, UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.pagination import OTPDeliveryCursorPagination, UGCModerationQueueCursorPagination
from apps.ugc.selectors import get_moderation_queue_queryset
from apps.ugc.serializers import (
    AdminMediaReplaceSerializer,
    BrandedMediaUploadSerializer,
    ModerationLogAdminSerializer,
    ModerationQueueItemSerializer,
    OTPDeliveryAdminSerializer,
    SubmissionReportAdminSerializer,
    UGCUserProfileAdminSerializer,
    UGC_PUBLICATION_LEVEL_KEY,
    UGC_PUBLICATION_LEVELS,
    UserNewsSubmissionAdminUpdateSerializer,
    UserNewsSubmissionAdminSerializer,
)
from apps.ugc.services.admin_media_service import (
    AdminMediaService,
    LastMediaItemError,
    MediaReplacementError,
)
from apps.ugc.services.moderation_service import ModerationService
from apps.ugc.validators.workflow_validator import WorkflowTransitionError


class UGCAdminQueueView(APIView):
    permission_classes = [IsUGCAdmin]
    pagination_class = UGCModerationQueueCursorPagination

    @extend_schema(tags=['UGC Admin'], responses={200: ModerationQueueItemSerializer(many=True)})
    def get(self, request):
        queryset = get_moderation_queue_queryset(request.query_params)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = ModerationQueueItemSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class UGCAdminDashboardView(APIView):
    permission_classes = [IsUGCAdmin]

    @extend_schema(tags=['UGC Admin'], responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        submissions = UserNewsSubmission.objects.all()
        status_counts = dict(
            submissions.values('status').annotate(count=Count('id')).values_list('status', 'count')
        )
        queue_queryset = get_moderation_queue_queryset({})[:10]
        return Response({
            'status_counts': status_counts,
            'pending_total': sum(status_counts.get(status_key, 0) for status_key in (
                UserNewsSubmission.Status.PENDING,
                UserNewsSubmission.Status.PENDING_REVIEW,
                UserNewsSubmission.Status.UNDER_REVIEW,
                UserNewsSubmission.Status.FLAGGED,
            )),
            'duplicate_flagged_count': submissions.filter(duplicate_flagged=True).count(),
            'failed_upload_count': submissions.filter(upload_status=UserNewsSubmission.UploadStatus.FAILED).count(),
            'review_required_count': submissions.filter(validation_status=UserNewsSubmission.ValidationStatus.REVIEW_REQUIRED).count(),
            'open_report_count': SubmissionReport.objects.filter(status=SubmissionReport.Status.PENDING).count(),
            'reporter_count': UGCUserProfile.objects.count(),
            'blocked_reporter_count': UGCUserProfile.objects.filter(is_blocked_uploader=True).count(),
            'recent_queue': ModerationQueueItemSerializer(queue_queryset, many=True).data,
        })


class OTPDeliveryAdminListView(APIView):
    permission_classes = [IsUGCAdmin]
    pagination_class = OTPDeliveryCursorPagination

    @extend_schema(tags=['UGC Admin'], responses={200: OTPDeliveryAdminSerializer(many=True)})
    def get(self, request):
        queryset = OTPDelivery.objects.select_related('otp').all()
        mobile = request.query_params.get('mobile')
        provider = request.query_params.get('provider')
        status_value = request.query_params.get('status')
        created_from = request.query_params.get('created_from')
        created_to = request.query_params.get('created_to')
        if mobile:
            queryset = queryset.filter(mobile=mobile)
        if provider:
            queryset = queryset.filter(provider=provider)
        if status_value:
            queryset = queryset.filter(status=status_value)
        if created_from:
            queryset = queryset.filter(created_at__gte=created_from)
        if created_to:
            queryset = queryset.filter(created_at__lte=created_to)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = OTPDeliveryAdminSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class UGCAdminSubmissionDetailView(APIView):
    permission_classes = [IsUGCAdmin]
    deletable_statuses = {
        UserNewsSubmission.Status.PENDING,
        UserNewsSubmission.Status.PENDING_REVIEW,
        UserNewsSubmission.Status.REJECTED,
        UserNewsSubmission.Status.UNPUBLISHED,
    }

    @extend_schema(tags=['UGC Admin'], responses={200: UserNewsSubmissionAdminSerializer})
    def get(self, request, submission_id):
        try:
            submission = UserNewsSubmission.objects.select_related('user').annotate(
                report_count=Count('reports')
            ).get(id=submission_id)
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(UserNewsSubmissionAdminSerializer(submission).data)

    @extend_schema(
        tags=['UGC Admin'],
        request=UserNewsSubmissionAdminUpdateSerializer,
        responses={200: UserNewsSubmissionAdminSerializer},
        examples=[
            OpenApiExample(
                'Admin submission metadata update',
                value={
                    'title': 'Updated verified local story',
                    'description': 'Editor-corrected description.',
                    'category': 'local',
                    'state': 'Telangana',
                    'district': 'Suryapet',
                    'subdistrict': 'Mothey',
                    'village': 'Kesaram',
                    'publication_level': 'district',
                    'admin_notes': 'Location corrected by editor.',
                },
                request_only=True,
            )
        ],
    )
    def patch(self, request, submission_id):
        try:
            submission = UserNewsSubmission.objects.select_related('user').annotate(
                report_count=Count('reports')
            ).get(id=submission_id)
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = UserNewsSubmissionAdminUpdateSerializer(submission, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changed_fields = [
            field for field, value in serializer.validated_data.items()
            if field != 'publication_level' and getattr(submission, field) != value
        ]
        requested_level = serializer.validated_data.get('publication_level')
        current_level = (submission.media_metadata or {}).get(UGC_PUBLICATION_LEVEL_KEY, 'local')
        if requested_level is not None and requested_level != current_level:
            changed_fields.append('publication_level')
        submission = serializer.save()
        if changed_fields:
            ModerationLog.objects.create(
                submission=submission,
                admin_user=request.user,
                action=ModerationLog.Action.EDIT,
                old_status=submission.status,
                new_status=submission.status,
                notes=f"Updated fields: {', '.join(sorted(changed_fields))}",
            )
        submission = UserNewsSubmission.objects.select_related('user').annotate(
            report_count=Count('reports')
        ).get(id=submission.id)
        return Response(UserNewsSubmissionAdminSerializer(submission).data)

    @extend_schema(tags=['UGC Admin'], request=None, responses={204: None})
    @transaction.atomic
    def delete(self, request, submission_id):
        try:
            submission = UserNewsSubmission.objects.select_for_update().get(id=submission_id)
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        if submission.status not in self.deletable_statuses:
            return Response(
                {'detail': 'Approved or active-review submissions must be unpublished or resolved before permanent deletion.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from apps.notifications.models import Notification

        Notification.objects.filter(
            content_type='ugc',
            content_id=submission.pk,
            status__in=[Notification.StatusChoice.PENDING, Notification.StatusChoice.PROCESSING],
        ).update(status=Notification.StatusChoice.CANCELLED)
        submission.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class UGCAdminBrandedMediaUploadView(APIView):
    permission_classes = [IsUGCAdmin]

    @extend_schema(
        tags=['UGC Admin'],
        request=BrandedMediaUploadSerializer,
        responses={200: UserNewsSubmissionAdminSerializer},
        examples=[
            OpenApiExample(
                'Branded media upload multipart request',
                value={
                    'file': '<binary branded image or video>',
                    'thumbnail': '<optional binary thumbnail>',
                    'notes': 'Watermark added by admin',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request, submission_id):
        serializer = BrandedMediaUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            submission = AdminMediaService.replace(
                submission_id,
                serializer.validated_data['file'],
                thumbnail=serializer.validated_data.get('thumbnail'),
                admin_user=request.user,
                notes=serializer.validated_data.get('notes') or '',
            )
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        except MediaReplacementError as exc:
            payload = {'detail': str(exc)}
            if exc.errors:
                payload['errors'] = exc.errors
            return Response(payload, status=status.HTTP_400_BAD_REQUEST)

        submission = UserNewsSubmission.objects.select_related('user').annotate(
            report_count=Count('reports')
        ).prefetch_related('media_items').get(pk=submission.pk)
        return Response(UserNewsSubmissionAdminSerializer(submission).data, status=status.HTTP_200_OK)


class UGCAdminMediaReplaceView(UGCAdminBrandedMediaUploadView):
    @extend_schema(
        tags=['UGC Admin'],
        request=AdminMediaReplaceSerializer,
        responses={200: UserNewsSubmissionAdminSerializer},
    )
    def post(self, request, submission_id):
        return super().post(request, submission_id)


class UGCAdminMediaDeleteView(APIView):
    permission_classes = [IsUGCAdmin]

    @extend_schema(
        tags=['UGC Admin'],
        request=inline_serializer(
            name='UGCAdminMediaDeleteRequest',
            fields={'notes': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: UserNewsSubmissionAdminSerializer},
    )
    def delete(self, request, submission_id, media_item_id):
        notes = request.data.get('notes', '') if hasattr(request.data, 'get') else ''
        try:
            submission = AdminMediaService.remove(
                submission_id,
                media_item_id,
                admin_user=request.user,
                notes=notes,
            )
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        except UserNewsSubmissionMedia.DoesNotExist:
            return Response({'detail': 'Media item not found.'}, status=status.HTTP_404_NOT_FOUND)
        except LastMediaItemError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        submission = UserNewsSubmission.objects.select_related('user').annotate(
            report_count=Count('reports')
        ).prefetch_related('media_items').get(pk=submission.pk)
        return Response(UserNewsSubmissionAdminSerializer(submission).data)


class UGCAdminActionView(APIView):
    permission_classes = [IsUGCAdmin]
    action = None

    @extend_schema(
        tags=['UGC Admin'],
        request=inline_serializer(
            name='UGCModerationActionRequest',
            fields={
                'notes': serializers.CharField(required=False, allow_blank=True),
                'publication_level': serializers.ChoiceField(
                    choices=[(level, level.title()) for level in UGC_PUBLICATION_LEVELS],
                    required=False,
                ),
            },
        ),
        responses={200: UserNewsSubmissionAdminSerializer},
        examples=[
            OpenApiExample('Moderation notes', value={'notes': 'Verified by editor.'}, request_only=True),
        ],
    )
    @transaction.atomic
    def post(self, request, submission_id):
        try:
            submission = UserNewsSubmission.objects.select_for_update().select_related('user').get(id=submission_id)
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)

        notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
        publication_level = request.data.get('publication_level') if hasattr(request.data, 'get') else None
        if publication_level and publication_level not in UGC_PUBLICATION_LEVELS:
            return Response({'detail': 'Invalid publication_level.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            updated = getattr(ModerationService, self.action)(submission, admin_user=request.user, notes=notes)
        except WorkflowTransitionError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if publication_level:
            metadata = dict(updated.media_metadata or {})
            metadata[UGC_PUBLICATION_LEVEL_KEY] = publication_level
            updated.media_metadata = metadata
            updated.save(update_fields=['media_metadata', 'updated_at'])
        return Response(UserNewsSubmissionAdminSerializer(updated).data)


class UGCAdminApproveView(UGCAdminActionView):
    action = 'approve'


class UGCAdminRejectView(UGCAdminActionView):
    action = 'reject'


class UGCAdminFlagView(UGCAdminActionView):
    action = 'flag'


class UGCAdminReopenView(UGCAdminActionView):
    action = 'reopen'


class UGCAdminUnpublishView(UGCAdminActionView):
    action = 'unpublish'


class UGCAdminRepublishView(UGCAdminActionView):
    action = 'republish'


class UGCAdminModerationLogListView(APIView):
    permission_classes = [IsUGCAdmin]
    pagination_class = UGCModerationQueueCursorPagination

    @extend_schema(tags=['UGC Admin'], responses={200: ModerationLogAdminSerializer(many=True)})
    def get(self, request):
        queryset = ModerationLog.objects.select_related('submission', 'admin_user').all()
        submission_id = request.query_params.get('submission_id')
        action = request.query_params.get('action')
        q = (request.query_params.get('q') or '').strip()
        if submission_id:
            queryset = queryset.filter(submission_id=submission_id)
        if action:
            queryset = queryset.filter(action=action)
        if q:
            queryset = queryset.filter(Q(submission__title__icontains=q) | Q(submission__mobile__icontains=q) | Q(admin_user__email__icontains=q))
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ModerationLogAdminSerializer(page, many=True).data)


class UGCAdminReportListView(APIView):
    permission_classes = [IsUGCAdmin]
    pagination_class = UGCModerationQueueCursorPagination

    @extend_schema(tags=['UGC Admin'], responses={200: SubmissionReportAdminSerializer(many=True)})
    def get(self, request):
        queryset = SubmissionReport.objects.select_related('submission', 'reporter_user').all()
        status_value = request.query_params.get('status')
        reason = request.query_params.get('reason')
        submission_id = request.query_params.get('submission_id')
        if status_value:
            queryset = queryset.filter(status=status_value)
        if reason:
            queryset = queryset.filter(reason=reason)
        if submission_id:
            queryset = queryset.filter(submission_id=submission_id)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(SubmissionReportAdminSerializer(page, many=True).data)


class UGCAdminReportActionView(APIView):
    permission_classes = [IsUGCAdmin]
    target_status = None

    @extend_schema(
        tags=['UGC Admin'],
        request=inline_serializer(
            name='UGCAdminReportActionRequest',
            fields={'notes': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: SubmissionReportAdminSerializer},
        examples=[
            OpenApiExample(
                'Report moderation action',
                value={'notes': 'Reviewed by editor.'},
                request_only=True,
            )
        ],
    )
    def post(self, request, report_id):
        try:
            report = SubmissionReport.objects.select_related('submission', 'reporter_user').get(id=report_id)
        except SubmissionReport.DoesNotExist:
            return Response({'detail': 'Report not found.'}, status=status.HTTP_404_NOT_FOUND)
        notes = request.data.get('notes', '') if hasattr(request.data, 'get') else ''
        if notes:
            report.notes = notes
        report.status = self.target_status
        report.save(update_fields=['status', 'notes'])
        return Response(SubmissionReportAdminSerializer(report).data)


class UGCAdminReportReviewView(UGCAdminReportActionView):
    target_status = SubmissionReport.Status.REVIEWED


class UGCAdminReportDismissView(UGCAdminReportActionView):
    target_status = SubmissionReport.Status.DISMISSED


class UGCAdminReporterDetailView(APIView):
    permission_classes = [IsUGCAdmin]

    @extend_schema(tags=['UGC Admin'], responses={200: UGCUserProfileAdminSerializer})
    def get(self, request, user_id):
        profile = UGCUserProfile.objects.select_related('user').annotate(
            submission_count=Count('user__ugc_submissions')
        ).filter(user_id=user_id).first()
        if not profile:
            return Response({'detail': 'Reporter profile not found.'}, status=status.HTTP_404_NOT_FOUND)
        recent_submissions = UserNewsSubmission.objects.filter(user_id=user_id).order_by('-created_at')[:10]
        data = UGCUserProfileAdminSerializer(profile).data
        data['recent_submissions'] = UserNewsSubmissionAdminSerializer(recent_submissions, many=True).data
        return Response(data)


class UGCAdminProfileActionView(APIView):
    permission_classes = [IsUGCAdmin]
    action = None

    @extend_schema(
        tags=['UGC Admin'],
        request=inline_serializer(
            name='UGCAdminProfileActionRequest',
            fields={'notes': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: UGCUserProfileAdminSerializer},
    )
    def post(self, request, submission_id):
        try:
            submission = UserNewsSubmission.objects.select_related('user').get(id=submission_id)
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
        profile = getattr(ModerationService, self.action)(submission, admin_user=request.user, notes=notes)
        return Response(UGCUserProfileAdminSerializer(profile).data)


class UGCAdminBlockUploaderView(UGCAdminProfileActionView):
    action = 'block_uploader'


class UGCAdminUnblockUploaderView(UGCAdminProfileActionView):
    action = 'unblock_uploader'


class UGCAdminIncreaseTrustView(UGCAdminProfileActionView):
    action = 'increase_trust'


class UGCAdminDecreaseTrustView(UGCAdminProfileActionView):
    action = 'decrease_trust'


class UGCAdminBulkActionView(APIView):
    permission_classes = [IsUGCAdmin]
    status_actions = {'approve', 'reject', 'flag'}
    profile_actions = {'block_uploader', 'unblock_uploader', 'increase_trust', 'decrease_trust'}

    @extend_schema(
        tags=['UGC Admin'],
        request=inline_serializer(
            name='UGCAdminBulkActionRequest',
            fields={
                'ids': serializers.ListField(child=serializers.UUIDField(), allow_empty=False),
                'action': serializers.ChoiceField(choices=['approve', 'reject', 'flag', 'block_uploader', 'unblock_uploader', 'increase_trust', 'decrease_trust']),
                'notes': serializers.CharField(required=False, allow_blank=True),
            },
        ),
        responses={200: OpenApiTypes.OBJECT, 207: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        ids = request.data.get('ids') or []
        action = request.data.get('action')
        notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
        if action not in self.status_actions | self.profile_actions:
            return Response({'detail': 'Invalid action.'}, status=status.HTTP_400_BAD_REQUEST)
        submissions = list(UserNewsSubmission.objects.select_related('user').filter(id__in=ids))
        results = {'updated': 0, 'errors': []}
        for submission in submissions:
            try:
                getattr(ModerationService, action)(submission, admin_user=request.user, notes=notes)
                results['updated'] += 1
            except WorkflowTransitionError as exc:
                results['errors'].append({'id': str(submission.id), 'detail': str(exc)})
        return Response(results, status=status.HTTP_207_MULTI_STATUS if results['errors'] else status.HTTP_200_OK)

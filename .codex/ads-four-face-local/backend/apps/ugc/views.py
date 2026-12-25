from django.conf import settings
from django.db.models import Count, Prefetch, Q
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers

from apps.ugc.persistence.submission_persistence import SubmissionPersistence
from apps.ugc.serializers import (
    FirebasePhoneVerificationSerializer,
    MediaUploadSerializer,
    ModerationQueueItemSerializer,
    ReporterSubmissionStatusSerializer,
    SendOTPSerializer,
    SubmissionReportCreateSerializer,
    SubmissionReportSerializer,
    UGCFeedItemSerializer,
    UserNewsSubmissionCreateSerializer,
    UserNewsSubmissionSerializer,
    VerifyOTPSerializer,
)
from apps.ugc.models import ModerationLog, SubmissionReport, UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.pagination import UGCFeedCursorPagination, UGCModerationQueueCursorPagination
from apps.ugc.services.duplicate_service import DuplicateService
from apps.ugc.services.media_service import MediaService
from apps.ugc.services.moderation_service import ModerationService
from apps.ugc.services.otp_service import OTPService, OTPServiceUnavailable, OTPThrottleError, OTPVerificationError
from apps.ugc.services.firebase_phone_verification import FirebaseUGCPhoneVerificationService
from apps.ugc.services.rate_limit_service import RateLimitService
from apps.ugc.services.review_alert_service import UGCReviewAlertService
from apps.ugc.services.upload_service import SubmissionValidationError, UploadService
from apps.ugc.services.engagement_service import UGCBookmarkService, UGCReactionService, attach_ugc_engagement
from apps.articles.services.reaction_service import ArticleReactionService, ReactionActor
from apps.core.openapi import envelope_serializer, error_envelope_serializer, list_envelope_serializer, object_envelope_serializer
from apps.core.client_ip import get_client_ip
from apps.core.content_language import resolve_content_language
from apps.core.throttles import GuestReportDeviceRateThrottle
from apps.ugc.selectors import get_moderation_queue_queryset, get_ugc_feed_queryset


REPORTER_PENDING_STATUSES = [
    UserNewsSubmission.Status.PENDING,
    UserNewsSubmission.Status.PENDING_REVIEW,
    UserNewsSubmission.Status.UNDER_REVIEW,
    UserNewsSubmission.Status.FLAGGED,
]

REPORTER_STATUS_FILTERS = {
    'pending': REPORTER_PENDING_STATUSES,
    'approved': [UserNewsSubmission.Status.APPROVED],
    'published': [UserNewsSubmission.Status.APPROVED],
    'rejected': [UserNewsSubmission.Status.REJECTED],
}


class SendOTPView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['UGC'],
        request=SendOTPSerializer,
        responses={
            200: envelope_serializer(
                'UGCSendOTPEnvelope',
                inline_serializer(
                    name='UGCSendOTPResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
    )
    def post(self, request):
        serializer = SendOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = OTPService.send_otp(
                serializer.validated_data['mobile'],
                user=request.user,
                ip_address=get_client_ip(request),
            )
        except OTPThrottleError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except OTPServiceUnavailable as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        payload = {'message': result.message}
        return Response(payload, status=status.HTTP_200_OK)

class VerifyOTPView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['UGC'],
        request=VerifyOTPSerializer,
        responses={
            200: envelope_serializer(
                'UGCVerifyOTPEnvelope',
                inline_serializer(
                    name='UGCVerifyOTPResponse',
                    fields={
                        'message': serializers.CharField(),
                        'verified': serializers.BooleanField(),
                    },
                ),
            )
        },
    )
    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            OTPService.verify_otp(
                mobile=serializer.validated_data['mobile'],
                otp=serializer.validated_data['otp'],
                user=request.user,
                ip_address=get_client_ip(request),
            )
        except OTPThrottleError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except OTPServiceUnavailable as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except OTPVerificationError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'message': 'OTP verified.', 'verified': True}, status=status.HTTP_200_OK)


class VerifyFirebasePhoneView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['UGC'],
        request=FirebasePhoneVerificationSerializer,
        responses={
            200: envelope_serializer(
                'UGCVerifyFirebasePhoneEnvelope',
                inline_serializer(
                    name='UGCVerifyFirebasePhoneResponse',
                    fields={
                        'message': serializers.CharField(),
                        'verified': serializers.BooleanField(),
                        'mobile': serializers.CharField(),
                        'reporter_level': serializers.CharField(),
                    },
                ),
            )
        },
        examples=[
            OpenApiExample(
                'UGC Firebase phone verification request',
                value={'id_token': '<firebase_id_token_from_flutter_phone_auth>'},
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = FirebasePhoneVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = FirebaseUGCPhoneVerificationService.verify_and_bind(
            user=request.user,
            id_token=serializer.validated_data['id_token'],
        )
        return Response(
            {
                'message': 'Mobile verified.',
                'verified': True,
                'mobile': result['mobile'],
                'reporter_level': result['reporter_level'],
            },
            status=status.HTTP_200_OK,
        )


class SubmitNewsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['UGC'],
        request=UserNewsSubmissionCreateSerializer,
        responses={201: object_envelope_serializer('UGCSubmitEnvelope', UserNewsSubmissionSerializer)},
        examples=[
            OpenApiExample(
                'UGC submission request',
                value={
                    'mobile': '9876543210',
                    'language': 'te',
                    'title': 'Suryapet road repair update',
                    'description': 'Local road repair work started near the market area.',
                    'category': 'local',
                    'content_type': 'video',
                    'media_url': '',
                    'thumbnail_url': '',
                    'location_lat': '17.141500',
                    'location_lon': '79.623600',
                    'village': '',
                    'subdistrict': 'Suryapet',
                    'district': 'Suryapet',
                    'state': 'Telangana',
                    'country': 'India',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = UserNewsSubmissionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data['language'] = (
            data.get('language')
            or getattr(request.user, 'preferred_language', None)
            or 'en'
        ).lower()
        try:
            UploadService.validate_submission_payload(data, user=request.user)
        except (SubmissionValidationError, DjangoValidationError) as exc:
            detail = exc.messages[0] if hasattr(exc, 'messages') else str(exc)
            return Response({'detail': detail}, status=status.HTTP_400_BAD_REQUEST)

        try:
            RateLimitService.mark_mobile_verified(request.user, data['mobile'])
        except OTPVerificationError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if not RateLimitService.verified_mobile_matches(request.user, data['mobile']):
            return Response({'detail': 'Submitted mobile does not match verified mobile.'}, status=status.HTTP_400_BAD_REQUEST)
        rate_limit = RateLimitService.can_upload(request.user)
        if not rate_limit.allowed:
            return Response({'detail': rate_limit.reason}, status=status.HTTP_400_BAD_REQUEST)

        duplicate = DuplicateService.detect(data)
        data['duplicate_score'] = duplicate.duplicate_score
        data['duplicate_matches'] = duplicate.duplicate_matches
        data['duplicate_flagged'] = duplicate.review_required

        submission = SubmissionPersistence.create_submission(request.user, data)
        ModerationService.submit_for_review(submission)
        UGCReviewAlertService.enqueue_for_submission(submission)
        if duplicate.review_required:
            ModerationService.flag(submission, notes='Probable duplicate detected.')
        RateLimitService.increment_upload_counter(request.user)

        return Response(
            UserNewsSubmissionSerializer(submission).data,
            status=status.HTTP_201_CREATED,
        )


class UploadMediaView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['UGC'],
        request=MediaUploadSerializer,
        responses={200: object_envelope_serializer('UGCMediaUploadEnvelope', UserNewsSubmissionSerializer)},
        examples=[
            OpenApiExample(
                'UGC media upload multipart request',
                value={
                    'submission_id': '7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39',
                    'mobile': '9876543210',
                    'media_type': 'video',
                    'file': '<binary file>',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = MediaUploadSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            UploadService.validate_submission_payload({'mobile': data['mobile']}, user=request.user)
        except (SubmissionValidationError, DjangoValidationError) as exc:
            detail = exc.messages[0] if hasattr(exc, 'messages') else str(exc)
            return Response({'detail': detail}, status=status.HTTP_400_BAD_REQUEST)

        try:
            RateLimitService.mark_mobile_verified(request.user, data['mobile'])
        except OTPVerificationError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if not RateLimitService.verified_mobile_matches(request.user, data['mobile']):
            return Response({'detail': 'Submitted mobile does not match verified mobile.'}, status=status.HTTP_400_BAD_REQUEST)
        rate_limit = RateLimitService.can_upload(request.user)
        if not rate_limit.allowed:
            return Response({'detail': rate_limit.reason}, status=status.HTTP_400_BAD_REQUEST)

        try:
            submission = UserNewsSubmission.objects.get(
                id=data['submission_id'],
                user=request.user,
                mobile=data['mobile'],
            )
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)

        media_service = MediaService()
        files = request.FILES.getlist('files') or request.FILES.getlist('file')
        if not files and data.get('file'):
            files = [data['file']]
        max_items = int(getattr(settings, 'UGC_MAX_MEDIA_ITEMS', 10) or 10)
        existing_count = submission.media_items.count()
        if existing_count + len(files) > max_items:
            return Response(
                {'detail': f'UGC submission can contain at most {max_items} media files.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            media_types = self._media_types_for_upload(data, len(files))
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        validations = [
            media_service.validate_media(file_obj, media_type)
            for file_obj, media_type in zip(files, media_types)
        ]
        invalid = [
            {'filename': item.metadata.get('filename', ''), 'errors': item.errors}
            for item in validations
            if not item.valid
        ]
        if invalid:
            submission.upload_status = UserNewsSubmission.UploadStatus.FAILED
            submission.validation_status = UserNewsSubmission.ValidationStatus.INVALID
            submission.media_type = media_types[0] if media_types else data['media_type']
            submission.media_metadata = {'errors': invalid}
            submission.save(
                update_fields=['upload_status', 'validation_status', 'media_type', 'media_metadata', 'updated_at']
            )
            return Response(
                {'detail': 'Media validation failed.', 'errors': invalid},
                status=status.HTTP_400_BAD_REQUEST,
            )

        submission.upload_status = UserNewsSubmission.UploadStatus.PROCESSING
        submission.save(update_fields=['upload_status', 'updated_at'])

        media_rows = []
        results = []
        with transaction.atomic():
            for index, (file_obj, media_type) in enumerate(zip(files, media_types)):
                result = media_service.upload_media(submission, file_obj, media_type)
                results.append(result)
                media_rows.append(UserNewsSubmissionMedia(
                    submission=submission,
                    media_type=media_type,
                    media_url=result.url,
                    thumbnail_url=result.thumbnail_url or '',
                    original_media_url=result.url,
                    media_metadata=result.metadata,
                    upload_status=UserNewsSubmission.UploadStatus.READY,
                    validation_status=UserNewsSubmission.ValidationStatus.VALID,
                    sort_order=existing_count + index,
                    is_primary=not submission.media_url and index == 0,
                ))
            UserNewsSubmissionMedia.objects.bulk_create(media_rows)

            primary = media_rows[0]
            submission.media_type = primary.media_type
            submission.media_url = primary.media_url
            if not submission.original_media_url:
                submission.original_media_url = primary.media_url
            submission.thumbnail_url = primary.thumbnail_url if primary.media_type == UserNewsSubmission.MediaType.IMAGE else ''
            submission.media_metadata = results[0].metadata if results else {}
            submission.upload_status = UserNewsSubmission.UploadStatus.PROCESSING
            submission.validation_status = UserNewsSubmission.ValidationStatus.VALID
            submission.save(
                update_fields=[
                    'media_type',
                    'media_url',
                    'original_media_url',
                    'thumbnail_url',
                    'media_metadata',
                    'upload_status',
                    'validation_status',
                    'updated_at',
                ]
            )
        from apps.ugc.tasks import process_ugc_media

        process_ugc_media.delay(str(submission.id))
        submission.refresh_from_db()
        return Response(UserNewsSubmissionSerializer(submission).data, status=status.HTTP_200_OK)

    @staticmethod
    def _media_types_for_upload(data, file_count: int) -> list[str]:
        raw_media_types = str(data.get('media_types') or '').strip()
        valid_types = set(UserNewsSubmission.MediaType.values)
        if raw_media_types:
            media_types = [item.strip() for item in raw_media_types.split(',') if item.strip()]
            if len(media_types) != file_count:
                raise ValueError('media_types must match the number of uploaded files.')
            invalid = [item for item in media_types if item not in valid_types]
            if invalid:
                raise ValueError('Invalid media_types value.')
            if len(media_types) == file_count:
                return media_types
        media_type = data['media_type']
        if media_type not in valid_types:
            raise ValueError('Invalid media_type value.')
        return [media_type] * file_count


class ReporterDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['UGC Reporter'],
        responses={
            200: envelope_serializer(
                'UGCReporterDashboardEnvelope',
                inline_serializer(
                    name='UGCReporterDashboard',
                    fields={
                        'total_submissions': serializers.IntegerField(),
                        'pending_count': serializers.IntegerField(),
                        'approved_count': serializers.IntegerField(),
                        'published_count': serializers.IntegerField(),
                        'rejected_count': serializers.IntegerField(),
                        'trust_score': serializers.IntegerField(),
                        'reporter_level': serializers.CharField(),
                        'verified_mobile': serializers.CharField(allow_null=True),
                        'mobile_verified': serializers.BooleanField(),
                        'recent_submissions': UserNewsSubmissionSerializer(many=True),
                    },
                ),
            ),
            401: error_envelope_serializer('UGCReporterDashboardAuthErrorEnvelope'),
        },
    )
    def get(self, request):
        media_queryset = UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')
        queryset = UserNewsSubmission.objects.filter(user=request.user).prefetch_related(
            Prefetch('media_items', queryset=media_queryset)
        )
        counts = queryset.aggregate(
            total_submissions=Count('id'),
            pending_count=Count('id', filter=Q(status__in=REPORTER_PENDING_STATUSES)),
            approved_count=Count('id', filter=Q(status=UserNewsSubmission.Status.APPROVED)),
            rejected_count=Count('id', filter=Q(status=UserNewsSubmission.Status.REJECTED)),
        )
        profile = RateLimitService.get_profile(request.user)
        recent_submissions = queryset.order_by('-created_at', '-id')[:5]
        approved_count = counts['approved_count'] or 0

        return Response(
            {
                'total_submissions': counts['total_submissions'] or 0,
                'pending_count': counts['pending_count'] or 0,
                'approved_count': approved_count,
                'published_count': approved_count,
                'rejected_count': counts['rejected_count'] or 0,
                'trust_score': profile.trust_score,
                'reporter_level': profile.reporter_level,
                'verified_mobile': profile.verified_mobile if profile.mobile_verified_at and profile.verified_mobile else None,
                'mobile_verified': bool(profile.mobile_verified_at and profile.verified_mobile),
                'recent_submissions': UserNewsSubmissionSerializer(recent_submissions, many=True).data,
            },
            status=status.HTTP_200_OK,
        )


class ReporterSubmissionsView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = UGCModerationQueueCursorPagination

    @extend_schema(
        tags=['UGC Reporter'],
        parameters=[
            OpenApiParameter(
                'status',
                str,
                required=False,
                enum=list(REPORTER_STATUS_FILTERS.keys()),
                description='Filter own submissions by reporter-facing status.',
            ),
            OpenApiParameter('cursor', str, required=False, description='Cursor token for pagination.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page; maximum 100.'),
        ],
        responses={
            200: list_envelope_serializer('UGCReporterSubmissionsEnvelope', UserNewsSubmissionSerializer),
            400: error_envelope_serializer('UGCReporterSubmissionsValidationErrorEnvelope'),
            401: error_envelope_serializer('UGCReporterSubmissionsAuthErrorEnvelope'),
        },
    )
    def get(self, request):
        queryset = (
            UserNewsSubmission.objects
            .filter(user=request.user)
            .prefetch_related(Prefetch('media_items', queryset=UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')))
            .order_by('-created_at', '-id')
        )
        status_filter = request.query_params.get('status')
        if status_filter:
            statuses = REPORTER_STATUS_FILTERS.get(status_filter.lower())
            if statuses is None:
                return Response({'detail': 'Invalid status filter.'}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(status__in=statuses)

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = UserNewsSubmissionSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class ReporterSubmissionStatusView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['UGC Reporter'],
        responses={
            200: object_envelope_serializer('UGCReporterSubmissionStatusEnvelope', ReporterSubmissionStatusSerializer),
            401: error_envelope_serializer('UGCReporterSubmissionStatusAuthErrorEnvelope'),
            404: error_envelope_serializer('UGCReporterSubmissionStatusNotFoundEnvelope'),
        },
    )
    def get(self, request, submission_id):
        media_queryset = UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')
        log_queryset = ModerationLog.objects.order_by('created_at', 'id')
        try:
            submission = (
                UserNewsSubmission.objects
                .filter(user=request.user)
                .prefetch_related(
                    Prefetch('media_items', queryset=media_queryset),
                    Prefetch('moderation_logs', queryset=log_queryset),
                )
                .get(id=submission_id)
            )
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(ReporterSubmissionStatusSerializer(submission).data, status=status.HTTP_200_OK)


class ReportSubmissionView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle, GuestReportDeviceRateThrottle]
    throttle_scope = 'article_comment_report'

    @extend_schema(
        tags=['UGC'],
        request=SubmissionReportCreateSerializer,
        responses={201: object_envelope_serializer('UGCReportEnvelope', SubmissionReportSerializer)},
    )
    def post(self, request):
        serializer = SubmissionReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user if request.user and request.user.is_authenticated else None
        guest_actor_hash = ''
        if not user:
            device_id = (request.headers.get('X-Device-ID') or '').strip()
            if not device_id:
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'device_id': 'X-Device-ID is required for guest reports.'})
            guest_actor_hash = ArticleReactionService.hash_guest_actor(device_id)
        try:
            submission = UserNewsSubmission.objects.get(id=data['submission_id'])
        except UserNewsSubmission.DoesNotExist:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)

        lookup = {'submission': submission}
        if user:
            lookup['reporter_user'] = user
        else:
            lookup['guest_actor_hash'] = guest_actor_hash
        report, created = SubmissionReport.objects.get_or_create(
            **lookup,
            defaults={
                'reporter_user': user,
                'guest_actor_hash': guest_actor_hash,
                'reason': data['reason'],
                'notes': data.get('notes', ''),
            },
        )
        if not created:
            actor_label = 'user' if user else 'device'
            return Response({'detail': f'Submission already reported by this {actor_label}.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response(SubmissionReportSerializer(report).data, status=status.HTTP_201_CREATED)


class UGCReactionView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'article_reaction'

    @staticmethod
    def _actor(request):
        return ArticleReactionService.actor_from_request(request)

    @extend_schema(
        auth=[],
        tags=['UGC'],
        description='Set a like or dislike for an approved citizen post. JWT or X-Device-ID is required.',
        parameters=[OpenApiParameter('X-Device-ID', str, required=False, location=OpenApiParameter.HEADER)],
        request=inline_serializer(
            name='UGCReactionSetRequest',
            fields={'reaction_type': serializers.ChoiceField(choices=['like', 'dislike'])},
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def put(self, request, submission_id):
        reaction_type = request.data.get('reaction_type') if isinstance(request.data, dict) else None
        payload = UGCReactionService.set_reaction(
            submission_id=str(submission_id),
            actor=self._actor(request),
            reaction_type=reaction_type,
        )
        return Response(payload)

    @extend_schema(
        auth=[],
        tags=['UGC'],
        description='Remove the current actor reaction from an approved citizen post.',
        parameters=[OpenApiParameter('X-Device-ID', str, required=False, location=OpenApiParameter.HEADER)],
        request=None,
        responses={200: OpenApiTypes.OBJECT},
    )
    def delete(self, request, submission_id):
        payload = UGCReactionService.remove_reaction(
            submission_id=str(submission_id),
            actor=self._actor(request),
        )
        return Response(payload)


class UGCBookmarkToggleView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['UGC'],
        request=None,
        responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT},
    )
    def post(self, request, submission_id):
        payload, created = UGCBookmarkService.toggle(
            submission_id=str(submission_id),
            user=request.user,
        )
        return Response(payload, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class UGCFeedView(APIView):
    permission_classes = [AllowAny]
    pagination_class = UGCFeedCursorPagination

    @extend_schema(
        auth=[],
        tags=['UGC'],
        parameters=[
            OpenApiParameter('state', str, required=False),
            OpenApiParameter('district', str, required=False),
            OpenApiParameter('city', str, required=False),
            OpenApiParameter('village', str, required=False),
            OpenApiParameter('subdistrict', str, required=False),
            OpenApiParameter('scope', str, required=False, enum=['main', 'local'], description='main = broad ranked feed; local = strict location-filtered feed.'),
            OpenApiParameter('lang', str, required=False, description='Language code or all.'),
            OpenApiParameter('cursor', str, required=False, description='Cursor token for pagination.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page; maximum 50.'),
        ],
        responses={200: list_envelope_serializer('UGCFeedEnvelope', UGCFeedItemSerializer)},
    )
    def get(self, request):
        location = {
            'state': request.query_params.get('state') or '',
            'district': request.query_params.get('district') or request.query_params.get('city') or '',
            'city': request.query_params.get('city') or '',
            'village': request.query_params.get('village') or '',
            'subdistrict': request.query_params.get('subdistrict') or '',
        }
        scope = request.query_params.get('scope', 'main')
        scope = scope if scope in {'main', 'local'} else 'main'
        queryset = get_ugc_feed_queryset(
            user=request.user,
            location=location,
            scope=scope,
            language=resolve_content_language(request),
        )
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        actor = self._reaction_actor(request)
        attach_ugc_engagement(
            page,
            actor=actor,
            user=request.user if request.user.is_authenticated else None,
        )
        serializer = UGCFeedItemSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @staticmethod
    def _reaction_actor(request):
        if request.user.is_authenticated:
            return ReactionActor(user=request.user)
        device_id = (request.headers.get('X-Device-ID') or '').strip()
        if not device_id:
            return None
        return ReactionActor(guest_actor_hash=ArticleReactionService.hash_guest_actor(device_id))


class UGCDetailView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(auth=[], tags=['UGC'], responses={200: UGCFeedItemSerializer})
    def get(self, request, submission_id):
        from django.shortcuts import get_object_or_404
        from rest_framework.exceptions import NotFound
        from apps.notifications.publication import PublicationNotificationService
        if request.user.is_authenticated:
            own_item = (
                UserNewsSubmission.objects
                .prefetch_related(Prefetch('media_items', queryset=UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')))
                .filter(pk=submission_id, user=request.user)
                .first()
            )
            if own_item:
                attach_ugc_engagement([own_item], actor=UGCFeedView._reaction_actor(request), user=request.user)
                return Response(UGCFeedItemSerializer(own_item).data)
        location = {key: request.query_params.get(key, '') for key in ('state', 'district', 'village', 'subdistrict')}
        item = get_object_or_404(get_ugc_feed_queryset(user=request.user, location=location), pk=submission_id)
        if not PublicationNotificationService.visible('ugc', item):
            raise NotFound()
        actor = UGCFeedView._reaction_actor(request)
        attach_ugc_engagement(
            [item],
            actor=actor,
            user=request.user if request.user.is_authenticated else None,
        )
        return Response(UGCFeedItemSerializer(item).data)


class UGCModerationQueueView(APIView):
    permission_classes = [IsAdminUser]
    pagination_class = UGCModerationQueueCursorPagination

    @extend_schema(tags=['UGC Admin'], responses={200: ModerationQueueItemSerializer(many=True)})
    def get(self, request):
        queryset = get_moderation_queue_queryset(request.query_params)
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = ModerationQueueItemSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

from django.shortcuts import get_object_or_404
from django.conf import settings
from django.core.files.storage import default_storage
from django.utils import timezone
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema, inline_serializer
from rest_framework import status
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from pathlib import Path
import uuid
import boto3

from django.db.models import Count, Q

from apps.articles.models import (
    Article,
    ArticleMedia,
    ArticleComment,
    ArticleCommentModerationLog,
    ArticleCommentReport,
    ArticleReaction,
    ArticleReport,
    ArticleWorkflowLog,
    Blog,
    LiveNews,
    NewsVideo,
    RecommendationStats,
    ReadingHistory,
    TTSCache,
    TTSMetrics,
)
from apps.articles.serializers import (
    ArticleReactionAdminSerializer,
    ArticleReportAdminSerializer,
    ArticleCommentModerationLogAdminSerializer,
    ArticleWorkflowLogAdminSerializer,
    ArticleCreateSerializer,
    ArticleAdminSerializer,
    ArticleAdminUpdateSerializer,
    ArticleEditorialQueueSerializer,
    ArticleMediaUploadSerializer,
    ArticleMediaUpdateSerializer,
    ArticleThumbnailUploadRequestSerializer,
    ArticleThumbnailUploadResponseSerializer,
    AdminNewsVideoSerializer,
    ArticleCommentAdminSerializer,
    ArticleCommentReportAdminSerializer,
    BlogAdminSerializer,
    LiveNewsSerializer,
    RecommendationStatsAdminSerializer,
    ReadingHistoryAdminSerializer,
    TTSCacheAdminSerializer,
    TTSMetricsAdminSerializer,
)
from apps.articles.services.reaction_service import ArticleReactionService
from apps.articles.services.comment_service import ArticleCommentService
from apps.articles.services.editorial_service import EditorialService
from apps.articles.validators.workflow_validator import ArticleWorkflowTransitionError
from apps.core.pagination import CursorPagination
from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.core.permissions import IsArticleAdmin


class ArticleReactionAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_reactions_list',
        tags=['Admin Article Reactions'],
        description='Admin-only list of article reactions. Read-only inspection endpoint for moderation and analytics support.',
        parameters=[
            OpenApiParameter(name='article', type=str, required=False, description='Filter by article UUID.'),
            OpenApiParameter(name='user', type=str, required=False, description='Filter by user UUID. Guest reactions have no user.'),
            OpenApiParameter(name='reaction_type', type=str, required=False, enum=ArticleReaction.ReactionType.values),
            OpenApiParameter(name='created_from', type=str, required=False, description='Filter reactions created at or after this ISO datetime/date.'),
            OpenApiParameter(name='created_to', type=str, required=False, description='Filter reactions created at or before this ISO datetime/date.'),
            OpenApiParameter(name='cursor', type=str, required=False),
            OpenApiParameter(name='page_size', type=int, required=False),
        ],
        responses={200: list_envelope_serializer('ArticleReactionAdminListEnvelope', ArticleReactionAdminSerializer)},
    )
    def get(self, request):
        queryset = (
            ArticleReaction.objects
            .select_related('article', 'user')
            .order_by('-created_at', '-id')
        )
        article_id = request.query_params.get('article')
        user_id = request.query_params.get('user')
        reaction_type = request.query_params.get('reaction_type')
        created_from = request.query_params.get('created_from')
        created_to = request.query_params.get('created_to')

        if article_id:
            queryset = queryset.filter(article_id=article_id)
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        if reaction_type:
            queryset = queryset.filter(reaction_type=reaction_type)
        if created_from:
            queryset = queryset.filter(created_at__gte=created_from)
        if created_to:
            queryset = queryset.filter(created_at__lte=created_to)

        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ArticleReactionAdminSerializer(page, many=True).data)


class ArticleReportAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Article Reports'],
        parameters=[
            OpenApiParameter(name='status', type=str, required=False, enum=ArticleReport.Status.values),
            OpenApiParameter(name='reason', type=str, required=False, enum=ArticleReport.Reason.values),
            OpenApiParameter(name='article_id', type=str, required=False),
            OpenApiParameter(name='cursor', type=str, required=False),
            OpenApiParameter(name='page_size', type=int, required=False),
        ],
        responses={200: list_envelope_serializer('ArticleReportAdminListEnvelope', ArticleReportAdminSerializer)},
    )
    def get(self, request):
        queryset = ArticleReport.objects.select_related('article', 'reporter', 'reviewed_by').order_by('-created_at', '-id')
        if request.query_params.get('status'):
            queryset = queryset.filter(status=request.query_params['status'])
        if request.query_params.get('reason'):
            queryset = queryset.filter(reason=request.query_params['reason'])
        if request.query_params.get('article_id'):
            queryset = queryset.filter(article_id=request.query_params['article_id'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ArticleReportAdminSerializer(page, many=True).data)


class ArticleReportAdminActionView(APIView):
    permission_classes = [IsArticleAdmin]
    target_status = None

    @extend_schema(
        tags=['Admin Article Reports'],
        request=inline_serializer(
            name='ArticleReportAdminActionRequest',
            fields={'notes': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: ArticleReportAdminSerializer},
    )
    def post(self, request, report_id):
        report = get_object_or_404(
            ArticleReport.objects.select_related('article', 'reporter', 'reviewed_by'),
            id=report_id,
        )
        report.status = self.target_status
        report.reviewed_by = request.user
        report.reviewed_at = timezone.now()
        notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
        if notes:
            report.notes = notes
        report.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'notes', 'updated_at'])
        return Response(ArticleReportAdminSerializer(report).data)


class ArticleReportAdminReviewView(ArticleReportAdminActionView):
    target_status = ArticleReport.Status.REVIEWED


class ArticleReportAdminDismissView(ArticleReportAdminActionView):
    target_status = ArticleReport.Status.DISMISSED


class ArticleReactionAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    def get_reaction(self, reaction_id):
        return get_object_or_404(
            ArticleReaction.objects.select_related('article', 'user'),
            id=reaction_id,
        )

    @extend_schema(
        operation_id='admin_api_articles_reactions_detail',
        tags=['Admin Article Reactions'],
        description='Admin-only reaction detail. No create/update endpoints exist because admins must not impersonate reactions.',
        responses={200: object_envelope_serializer('ArticleReactionAdminDetailEnvelope', ArticleReactionAdminSerializer)},
    )
    def get(self, request, reaction_id):
        return Response(ArticleReactionAdminSerializer(self.get_reaction(reaction_id)).data)

    @extend_schema(
        operation_id='admin_api_articles_reactions_delete',
        tags=['Admin Article Reactions'],
        description='Admin-only removal of a reaction. Uses the reaction service so article like/dislike counters stay correct.',
        responses={204: None},
    )
    def delete(self, request, reaction_id):
        ArticleReactionService.remove_reaction_by_id(reaction_id=str(reaction_id))
        return Response(status=status.HTTP_204_NO_CONTENT)


class ArticleCommentAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Article Comments'],
        parameters=[
            OpenApiParameter(name='status', type=str, required=False),
            OpenApiParameter(name='article_id', type=str, required=False),
            OpenApiParameter(name='author_id', type=str, required=False),
            OpenApiParameter(name='q', type=str, required=False),
            OpenApiParameter(name='cursor', type=str, required=False),
            OpenApiParameter(name='page_size', type=int, required=False),
        ],
        responses={200: ArticleCommentAdminSerializer(many=True)},
    )
    def get(self, request):
        queryset = (
            ArticleComment.objects
            .select_related('article', 'author', 'parent', 'reviewed_by', 'deleted_by')
            .annotate(report_count=Count('reports'))
            .order_by('-created_at', '-id')
        )
        status_value = request.query_params.get('status')
        article_id = request.query_params.get('article_id')
        author_id = request.query_params.get('author_id')
        q = (request.query_params.get('q') or '').strip()
        if status_value:
            queryset = queryset.filter(status=status_value)
        if article_id:
            queryset = queryset.filter(article_id=article_id)
        if author_id:
            queryset = queryset.filter(author_id=author_id)
        if q:
            queryset = queryset.filter(Q(content__icontains=q) | Q(article__title__icontains=q) | Q(author__email__icontains=q))
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ArticleCommentAdminSerializer(page, many=True).data)


class ArticleCommentAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    def get_comment(self, comment_id):
        return get_object_or_404(
            ArticleComment.objects.select_related('article', 'author', 'parent', 'reviewed_by', 'deleted_by').annotate(report_count=Count('reports')),
            id=comment_id,
        )

    @extend_schema(tags=['Admin Article Comments'], responses={200: ArticleCommentAdminSerializer})
    def get(self, request, comment_id):
        return Response(ArticleCommentAdminSerializer(self.get_comment(comment_id)).data)


class ArticleCommentAdminActionView(APIView):
    permission_classes = [IsArticleAdmin]
    target_status = None

    @extend_schema(
        tags=['Admin Article Comments'],
        request=inline_serializer(
            name='ArticleCommentModerationActionRequest',
            fields={'reason': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: ArticleCommentAdminSerializer},
    )
    def post(self, request, comment_id):
        reason = request.data.get('reason', '') if isinstance(request.data, dict) else ''
        comment = ArticleCommentService.moderate(
            comment_id=str(comment_id),
            new_status=self.target_status,
            actor=request.user,
            reason=reason,
            request=request,
        )
        comment = ArticleComment.objects.select_related('article', 'author', 'parent', 'reviewed_by', 'deleted_by').annotate(report_count=Count('reports')).get(id=comment.id)
        return Response(ArticleCommentAdminSerializer(comment).data)


class ArticleCommentAdminPublishView(ArticleCommentAdminActionView):
    target_status = ArticleComment.Status.PUBLISHED


class ArticleCommentAdminHoldView(ArticleCommentAdminActionView):
    target_status = ArticleComment.Status.HELD


class ArticleCommentAdminRejectView(ArticleCommentAdminActionView):
    target_status = ArticleComment.Status.REJECTED


class ArticleCommentAdminHideView(ArticleCommentAdminActionView):
    target_status = ArticleComment.Status.HIDDEN


class ArticleCommentAdminRestoreView(ArticleCommentAdminActionView):
    target_status = ArticleComment.Status.PUBLISHED


class ArticleCommentAdminRemoveView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Article Comments'],
        request=inline_serializer(
            name='ArticleCommentRemoveActionRequest',
            fields={'reason': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: ArticleCommentAdminSerializer},
    )
    def post(self, request, comment_id):
        reason = request.data.get('reason', '') if isinstance(request.data, dict) else ''
        comment = ArticleCommentService.delete_comment(
            comment_id=str(comment_id),
            actor=request.user,
            reason=reason or 'deleted from admin API',
            request=request,
        )
        comment = ArticleComment.objects.select_related('article', 'author', 'parent', 'reviewed_by', 'deleted_by').annotate(report_count=Count('reports')).get(id=comment.id)
        return Response(ArticleCommentAdminSerializer(comment).data)


class ArticleCommentReportAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Article Comments'],
        parameters=[
            OpenApiParameter(name='status', type=str, required=False),
            OpenApiParameter(name='reason', type=str, required=False),
            OpenApiParameter(name='comment_id', type=str, required=False),
            OpenApiParameter(name='cursor', type=str, required=False),
            OpenApiParameter(name='page_size', type=int, required=False),
        ],
        responses={200: ArticleCommentReportAdminSerializer(many=True)},
    )
    def get(self, request):
        queryset = ArticleCommentReport.objects.select_related('comment', 'reporter', 'reviewed_by').order_by('-created_at', '-id')
        status_value = request.query_params.get('status')
        reason = request.query_params.get('reason')
        comment_id = request.query_params.get('comment_id')
        if status_value:
            queryset = queryset.filter(status=status_value)
        if reason:
            queryset = queryset.filter(reason=reason)
        if comment_id:
            queryset = queryset.filter(comment_id=comment_id)
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ArticleCommentReportAdminSerializer(page, many=True).data)


class ArticleCommentModerationLogAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_comment_moderation_logs_list',
        tags=['Admin Article Comments'],
        description='Admin-only read-only audit log of article comment moderation changes.',
        parameters=[
            OpenApiParameter('comment', str, required=False),
            OpenApiParameter('article', str, required=False),
            OpenApiParameter('actor', str, required=False),
            OpenApiParameter('source', str, required=False, enum=ArticleCommentModerationLog.Source.values),
            OpenApiParameter('from_status', str, required=False),
            OpenApiParameter('to_status', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={
            200: list_envelope_serializer(
                'AdminArticleCommentModerationLogListEnvelope',
                ArticleCommentModerationLogAdminSerializer,
            )
        },
    )
    def get(self, request):
        queryset = (
            ArticleCommentModerationLog.objects
            .select_related('comment', 'comment__article', 'actor')
            .order_by('-created_at', '-id')
        )
        params = request.query_params
        if params.get('comment'):
            queryset = queryset.filter(comment_id=params['comment'])
        if params.get('article'):
            queryset = queryset.filter(comment__article_id=params['article'])
        if params.get('actor'):
            queryset = queryset.filter(actor_id=params['actor'])
        if params.get('source'):
            queryset = queryset.filter(source=params['source'])
        if params.get('from_status'):
            queryset = queryset.filter(from_status=params['from_status'])
        if params.get('to_status'):
            queryset = queryset.filter(to_status=params['to_status'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])

        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ArticleCommentModerationLogAdminSerializer(page, many=True).data)


class ArticleCommentModerationLogAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_comment_moderation_logs_detail',
        tags=['Admin Article Comments'],
        description='Admin-only read-only detail for one article comment moderation log.',
        responses={
            200: object_envelope_serializer(
                'AdminArticleCommentModerationLogDetailEnvelope',
                ArticleCommentModerationLogAdminSerializer,
            )
        },
    )
    def get(self, request, log_id):
        log = get_object_or_404(
            ArticleCommentModerationLog.objects.select_related('comment', 'comment__article', 'actor'),
            id=log_id,
        )
        return Response(ArticleCommentModerationLogAdminSerializer(log).data)


class ArticleWorkflowLogAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_workflow_logs_list',
        tags=['Admin Articles'],
        parameters=[
            OpenApiParameter('article', str, required=False),
            OpenApiParameter('actor', str, required=False),
            OpenApiParameter('action', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminArticleWorkflowLogListEnvelope', ArticleWorkflowLogAdminSerializer)},
    )
    def get(self, request):
        queryset = ArticleWorkflowLog.objects.select_related('article', 'actor').order_by('-created_at', '-id')
        params = request.query_params
        if params.get('article'):
            queryset = queryset.filter(article_id=params['article'])
        if params.get('actor'):
            queryset = queryset.filter(actor_id=params['actor'])
        if params.get('action'):
            queryset = queryset.filter(action=params['action'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ArticleWorkflowLogAdminSerializer(page, many=True).data)


class ReadingHistoryAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_reading_history_list',
        tags=['Admin Articles'],
        parameters=[
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('article', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminReadingHistoryListEnvelope', ReadingHistoryAdminSerializer)},
    )
    def get(self, request):
        queryset = ReadingHistory.objects.select_related('user', 'article').order_by('-created_at', '-id')
        params = request.query_params
        if params.get('user'):
            queryset = queryset.filter(user_id=params['user'])
        if params.get('article'):
            queryset = queryset.filter(article_id=params['article'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(ReadingHistoryAdminSerializer(page, many=True).data)


class TTSCacheAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_tts_cache_list',
        tags=['Admin Articles'],
        description='Admin-only read-only diagnostics for generated TTS cache rows.',
        parameters=[
            OpenApiParameter('status', str, required=False),
            OpenApiParameter('content_type', str, required=False),
            OpenApiParameter('object_id', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminTTSCacheListEnvelope', TTSCacheAdminSerializer)},
    )
    def get(self, request):
        queryset = TTSCache.objects.order_by('-created_at', '-id')
        params = request.query_params
        if params.get('status'):
            queryset = queryset.filter(status=params['status'])
        if params.get('content_type'):
            queryset = queryset.filter(content_type=params['content_type'])
        if params.get('object_id'):
            queryset = queryset.filter(object_id=params['object_id'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])

        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(TTSCacheAdminSerializer(page, many=True).data)


class TTSCacheAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_tts_cache_detail',
        tags=['Admin Articles'],
        description='Admin-only read-only detail for one generated TTS cache row.',
        responses={200: object_envelope_serializer('AdminTTSCacheDetailEnvelope', TTSCacheAdminSerializer)},
    )
    def get(self, request, tts_id):
        return Response(TTSCacheAdminSerializer(get_object_or_404(TTSCache, id=tts_id)).data)


class TTSMetricsAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_tts_metrics_list',
        tags=['Admin Articles'],
        description='Admin-only read-only diagnostics for daily TTS metrics.',
        parameters=[
            OpenApiParameter('date_from', str, required=False),
            OpenApiParameter('date_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminTTSMetricsListEnvelope', TTSMetricsAdminSerializer)},
    )
    def get(self, request):
        queryset = TTSMetrics.objects.order_by('-date', '-id')
        params = request.query_params
        if params.get('date_from'):
            queryset = queryset.filter(date__gte=params['date_from'])
        if params.get('date_to'):
            queryset = queryset.filter(date__lte=params['date_to'])

        paginator = CursorPagination()
        paginator.ordering = '-date'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(TTSMetricsAdminSerializer(page, many=True).data)


class TTSMetricsAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_tts_metrics_detail',
        tags=['Admin Articles'],
        description='Admin-only read-only detail for one daily TTS metrics row.',
        responses={200: object_envelope_serializer('AdminTTSMetricsDetailEnvelope', TTSMetricsAdminSerializer)},
    )
    def get(self, request, metric_id):
        return Response(TTSMetricsAdminSerializer(get_object_or_404(TTSMetrics, id=metric_id)).data)


class RecommendationStatsAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_recommendation_stats_list',
        tags=['Admin Articles'],
        description='Admin-only read-only diagnostics for per-article recommendation statistics.',
        parameters=[
            OpenApiParameter('article', str, required=False),
            OpenApiParameter('date_from', str, required=False),
            OpenApiParameter('date_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={
            200: list_envelope_serializer(
                'AdminRecommendationStatsListEnvelope',
                RecommendationStatsAdminSerializer,
            )
        },
    )
    def get(self, request):
        queryset = RecommendationStats.objects.select_related('article').order_by('-date', '-id')
        params = request.query_params
        if params.get('article'):
            queryset = queryset.filter(article_id=params['article'])
        if params.get('date_from'):
            queryset = queryset.filter(date__gte=params['date_from'])
        if params.get('date_to'):
            queryset = queryset.filter(date__lte=params['date_to'])

        paginator = CursorPagination()
        paginator.ordering = '-date'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(RecommendationStatsAdminSerializer(page, many=True).data)


class RecommendationStatsAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        operation_id='admin_api_articles_recommendation_stats_detail',
        tags=['Admin Articles'],
        description='Admin-only read-only detail for one recommendation statistics row.',
        responses={
            200: object_envelope_serializer(
                'AdminRecommendationStatsDetailEnvelope',
                RecommendationStatsAdminSerializer,
            )
        },
    )
    def get(self, request, stat_id):
        stat = get_object_or_404(RecommendationStats.objects.select_related('article'), id=stat_id)
        return Response(RecommendationStatsAdminSerializer(stat).data)


class ArticleAdminListView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Articles'],
        description='Admin article list. Use the detail endpoint to read or update thumbnail_url.',
        parameters=[
            OpenApiParameter(name='status', type=str, required=False, description='Filter by article status.'),
            OpenApiParameter(name='author', type=str, required=False, description='Filter by author user UUID.'),
            OpenApiParameter(name='category', type=str, required=False, description='Filter by category UUID.'),
            OpenApiParameter(name='category_slug', type=str, required=False, description='Filter by category slug.'),
            OpenApiParameter(name='language', type=str, required=False, description='Filter by article language code.'),
            OpenApiParameter(name='coverage_level', type=str, required=False, enum=['local', 'district', 'state', 'global'], description='Filter by article coverage level.'),
            OpenApiParameter(name='is_breaking', type=bool, required=False, description='Filter by breaking flag.'),
            OpenApiParameter(name='is_featured', type=bool, required=False, description='Filter by featured flag.'),
            OpenApiParameter(name='created_at', type=str, required=False, description='Filter by created date, YYYY-MM-DD.'),
        ],
        responses={200: ArticleEditorialQueueSerializer(many=True)},
    )
    def get(self, request):
        queryset = Article.all_objects.select_related('author', 'category', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village').filter(deleted_at__isnull=True)
        status_param = request.query_params.get('status')
        author_param = request.query_params.get('author')
        category_param = request.query_params.get('category')
        category_slug = request.query_params.get('category_slug')
        language = request.query_params.get('language')
        coverage_level = request.query_params.get('coverage_level')
        is_breaking = self._parse_bool(request.query_params.get('is_breaking'))
        is_featured = self._parse_bool(request.query_params.get('is_featured'))
        created_at = request.query_params.get('created_at')

        if status_param:
            queryset = queryset.filter(status=status_param)
        if author_param:
            queryset = queryset.filter(author_id=author_param)
        if category_param:
            try:
                category_id = uuid.UUID(str(category_param))
            except (TypeError, ValueError):
                return Response({'detail': 'category must be a valid UUID.'}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(category_id=category_id)
        if category_slug:
            queryset = queryset.filter(category__slug=category_slug)
        if language:
            queryset = queryset.filter(language=language)
        if coverage_level:
            normalized_coverage = str(coverage_level).strip().lower()
            if normalized_coverage not in {choice.value for choice in Article.CoverageLevel}:
                return Response({'detail': 'coverage_level must be one of: local, district, state, global.'}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(coverage_level=normalized_coverage)
        if is_breaking is not None:
            queryset = queryset.filter(is_breaking=is_breaking)
        if is_featured is not None:
            queryset = queryset.filter(is_featured=is_featured)
        if created_at:
            queryset = queryset.filter(created_at__date=created_at)

        queryset = queryset.order_by('-created_at', '-id')
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = ArticleEditorialQueueSerializer(page, many=True)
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

    @extend_schema(
        tags=['Admin Articles'],
        description=(
            'Create an article from the admin panel. Admin-created articles use the authenticated '
            'admin user as author and support draft, review, scheduled, and published statuses.'
        ),
        request=ArticleCreateSerializer,
        responses={201: ArticleAdminSerializer},
        examples=[
            OpenApiExample(
                'Admin article create request',
                value={
                    'title': 'Hyderabad Metro services extended',
                    'summary': 'Metro services will run longer for festival traffic.',
                    'content': 'Full article body content for the admin-created news story.',
                    'thumbnail_url': 'https://cdn.varadhi.example.com/articles/metro.jpg',
                    'thumbnail_upload': '<image file; multipart/form-data only>',
                    'category': '2d35a2f8-0e71-45c0-a2d1-fec74ec1b7ff',
                    'language': 'en',
                    'status': 'published',
                    'is_featured': False,
                    'is_breaking': True,
                    'state': 'Telangana',
                    'district': 'Hyderabad',
                    'city': 'Hyderabad',
                    'village': 'Madhapur',
                    'subdistrict': 'Serilingampally',
                    'coverage_level': 'local',
                    'priority_score': 10,
                    'seo_title': 'Hyderabad Metro services extended',
                    'seo_description': 'Metro services will run longer for festival traffic.',
                    'seo_tags': ['hyderabad', 'metro'],
                    'source_name': 'VARADHI Desk',
                },
                request_only=True,
            ),
            OpenApiExample(
                'Admin article create multipart form fields',
                value={
                    'title': 'Hyderabad Metro services extended',
                    'summary': 'Metro services will run longer for festival traffic.',
                    'content': 'Full article body content for the admin-created news story.',
                    'thumbnail_upload': '<select image file>',
                    'category': '2d35a2f8-0e71-45c0-a2d1-fec74ec1b7ff',
                    'language': 'en',
                    'status': 'published',
                    'is_featured': False,
                    'is_breaking': True,
                    'state': 'Telangana',
                    'district': 'Hyderabad',
                    'city': 'Hyderabad',
                    'village': 'Madhapur',
                    'subdistrict': 'Serilingampally',
                    'coverage_level': 'local',
                    'priority_score': 10,
                    'location_tags': '["Telangana","Hyderabad","Madhapur","Serilingampally"]',
                    'source_name': 'VARADHI Desk',
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = ArticleCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        article = serializer.save(author=request.user)

        if article.status == Article.StatusChoice.PUBLISHED:
            from apps.articles.services import ArticleService
            ArticleService.invalidate_feed_cache(article.language)

        return Response(
            ArticleAdminSerializer(article, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class BlogAdminListCreateView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(tags=['Admin Blogs'], responses={200: BlogAdminSerializer(many=True)})
    def get(self, request):
        queryset = Blog.all_objects.filter(deleted_at__isnull=True).select_related('author', 'category').order_by('-created_at')
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = BlogAdminSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(tags=['Admin Blogs'], request=BlogAdminSerializer, responses={201: BlogAdminSerializer})
    def post(self, request):
        serializer = BlogAdminSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        blog = serializer.save()
        return Response(BlogAdminSerializer(blog, context={'request': request}).data, status=status.HTTP_201_CREATED)


class BlogAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    def get_blog(self, blog_id):
        return get_object_or_404(Blog.all_objects.filter(deleted_at__isnull=True), id=blog_id)

    @extend_schema(tags=['Admin Blogs'], responses={200: BlogAdminSerializer})
    def get(self, request, blog_id):
        return Response(BlogAdminSerializer(self.get_blog(blog_id), context={'request': request}).data)

    @extend_schema(tags=['Admin Blogs'], request=BlogAdminSerializer, responses={200: BlogAdminSerializer})
    def patch(self, request, blog_id):
        blog = self.get_blog(blog_id)
        serializer = BlogAdminSerializer(blog, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        blog = serializer.save()
        return Response(BlogAdminSerializer(blog, context={'request': request}).data)

    @extend_schema(tags=['Admin Blogs'], responses={204: None})
    def delete(self, request, blog_id):
        blog = self.get_blog(blog_id)
        blog.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ArticleAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    def get_article(self, article_id):
        return get_object_or_404(
            Article.all_objects
            .select_related('author', 'category', 'canonical_state', 'canonical_district', 'canonical_subdistrict', 'canonical_village')
            .prefetch_related('media_items'),
            id=article_id,
            deleted_at__isnull=True,
        )

    @extend_schema(
        tags=['Admin Articles'],
        description='Get full admin article data, including thumbnail_url.',
        responses={200: ArticleAdminSerializer},
    )
    def get(self, request, article_id):
        article = self.get_article(article_id)
        return Response(ArticleAdminSerializer(article, context={'request': request}).data)

    @extend_schema(
        tags=['Admin Articles'],
        description=(
            'Update editable article fields. For API clients, set thumbnail_url to an existing CDN/S3 URL. '
            'The Django admin panel also has a thumbnail_upload form field that uploads a file and stores its URL in thumbnail_url.'
        ),
        request=ArticleAdminUpdateSerializer,
        responses={200: ArticleAdminSerializer},
        examples=[
            OpenApiExample(
                'Admin article update request',
                value={
                    'title': 'Updated article title',
                    'summary': 'Short article preview for feed cards.',
                    'content': 'Full article body content.',
                    'thumbnail_url': 'https://cdn.example.com/articles/photo.jpg',
                    'category': '2d35a2f8-0e71-45c0-a2d1-fec74ec1b7ff',
                    'language': 'en',
                    'is_featured': False,
                    'is_breaking': False,
                    'scheduled_at': '2026-06-06T10:30:00Z',
                    'seo_title': 'Updated SEO title',
                    'seo_description': 'Updated SEO description.',
                    'seo_tags': ['news', 'local'],
                    'source_url': 'https://example.com/source',
                    'source_name': 'Reporter',
                    'state': 'Tamil Nadu',
                    'district': 'Chennai',
                    'coverage_level': 'district',
                    'priority_score': 10,
                },
                request_only=True,
            ),
        ],
    )
    def patch(self, request, article_id):
        article = self.get_article(article_id)
        serializer = ArticleAdminUpdateSerializer(article, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(ArticleAdminSerializer(article, context={'request': request}).data)

    @extend_schema(
        tags=['Admin Articles'],
        description='Soft-delete an article from the admin panel.',
        responses={204: None},
    )
    def delete(self, request, article_id):
        article = self.get_article(article_id)
        article.delete()
        from apps.articles.services import ArticleService
        ArticleService.invalidate_feed_cache(article.language)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ArticleThumbnailUploadURLView(APIView):
    permission_classes = [IsArticleAdmin]

    CONTENT_TYPE_EXTENSIONS = {
        'image/jpeg': '.jpg',
        'image/png': '.png',
        'image/webp': '.webp',
    }

    @extend_schema(
        tags=['Admin Articles'],
        description=(
            'Create a presigned S3 POST target for direct thumbnail upload. '
            'Frontend uploads the selected image to upload_url with returned fields, '
            'then sends file_url as thumbnail_url in article create/update payload.'
        ),
        request=ArticleThumbnailUploadRequestSerializer,
        responses={200: ArticleThumbnailUploadResponseSerializer},
        examples=[
            OpenApiExample(
                'Request upload URL',
                value={'filename': 'cover.jpg', 'content_type': 'image/jpeg'},
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = ArticleThumbnailUploadRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        bucket = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '')
        region = getattr(settings, 'AWS_S3_REGION_NAME', '') or 'ap-south-1'
        if not bucket:
            return Response(
                {'detail': 'S3 upload is not configured.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        content_type = serializer.validated_data['content_type']
        suffix = Path(serializer.validated_data['filename']).suffix.lower()
        if suffix not in {'.jpg', '.jpeg', '.png', '.webp'}:
            suffix = self.CONTENT_TYPE_EXTENSIONS[content_type]
        if suffix == '.jpeg':
            suffix = '.jpg'

        key = f'articles/thumbnails/{uuid.uuid4().hex}{suffix}'
        max_size = int(getattr(settings, 'ARTICLE_THUMBNAIL_UPLOAD_MAX_BYTES', 5 * 1024 * 1024))
        expires_in = int(getattr(settings, 'ARTICLE_THUMBNAIL_UPLOAD_EXPIRES_SECONDS', 300))

        client_kwargs = {'region_name': region}
        access_key = getattr(settings, 'AWS_ACCESS_KEY_ID', '')
        secret_key = getattr(settings, 'AWS_SECRET_ACCESS_KEY', '')
        if access_key and secret_key:
            client_kwargs.update(
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
            )
        client = boto3.client('s3', **client_kwargs)
        presigned = client.generate_presigned_post(
            Bucket=bucket,
            Key=key,
            Fields={
                'Content-Type': content_type,
                'Cache-Control': 'max-age=86400',
            },
            Conditions=[
                {'Content-Type': content_type},
                {'Cache-Control': 'max-age=86400'},
                ['content-length-range', 1, max_size],
            ],
            ExpiresIn=expires_in,
        )

        custom_domain = getattr(settings, 'AWS_S3_CUSTOM_DOMAIN', '') or getattr(settings, 'AWS_CLOUDFRONT_DOMAIN', '')
        if custom_domain:
            file_url = f'https://{custom_domain.rstrip("/")}/{key}'
        else:
            file_url = f'https://{bucket}.s3.{region}.amazonaws.com/{key}'

        return Response({
            'upload_url': presigned['url'],
            'fields': presigned['fields'],
            'file_url': file_url,
            'key': key,
            'expires_in': expires_in,
            'max_size_bytes': max_size,
        })


class ArticleMediaUploadView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Articles'],
        description=(
            'Add one image or video to an article gallery. Existing article '
            'thumbnail_url/video_url fields remain as the primary fallback for old APK builds.'
        ),
        request=ArticleMediaUploadSerializer,
        responses={201: ArticleAdminSerializer},
        examples=[
            OpenApiExample(
                'Upload article media',
                value={
                    'media_type': 'image',
                    'file': '<binary file>',
                    'caption': 'Accident spot photo',
                    'sort_order': 1,
                    'is_primary': False,
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request, article_id):
        article = get_object_or_404(
            Article.all_objects.filter(deleted_at__isnull=True),
            id=article_id,
        )
        serializer = ArticleMediaUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        max_items = int(getattr(settings, 'ARTICLE_MAX_MEDIA_ITEMS', 10) or 10)
        if article.media_items.count() >= max_items:
            return Response(
                {'detail': f'Article can contain at most {max_items} media items.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_obj = data['file']
        media_type = data['media_type']
        from apps.ugc.validators.media_validator import validate_uploaded_media

        validation = validate_uploaded_media(file_obj, 'IMAGE' if media_type == Article.MediaType.IMAGE else 'VIDEO')
        if not validation.valid:
            return Response(
                {'detail': 'Media validation failed.', 'errors': validation.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        suffix = Path(getattr(file_obj, 'name', '')).suffix.lower()
        if not suffix:
            suffix = '.jpg' if media_type == Article.MediaType.IMAGE else '.mp4'
        saved_path = default_storage.save(f'articles/media/{article.id}/{uuid.uuid4().hex}{suffix}', file_obj)
        if not default_storage.exists(saved_path):
            return Response(
                {'detail': 'Media upload could not be verified in storage.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        media_url = default_storage.url(saved_path)
        if request and media_url.startswith('/'):
            media_url = request.build_absolute_uri(media_url)

        make_primary = bool(data.get('is_primary')) or not article.media_items.exists()
        if make_primary:
            article.media_items.update(is_primary=False)
        media = ArticleMedia.objects.create(
            article=article,
            media_type=media_type,
            url=media_url,
            thumbnail_url=data.get('thumbnail_url') or (media_url if media_type == Article.MediaType.IMAGE else ''),
            caption=data.get('caption', ''),
            sort_order=data.get('sort_order', article.media_items.count()),
            is_primary=make_primary,
        )
        if media.is_primary:
            ArticleCreateSerializer._sync_primary_article_media(article)
        if article.status == Article.StatusChoice.PUBLISHED:
            from apps.articles.services import ArticleService

            ArticleService.invalidate_feed_cache(article.language)
        article.refresh_from_db()
        return Response(
            ArticleAdminSerializer(article, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class ArticleMediaAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    @staticmethod
    def _get_media(article_id, media_id):
        return get_object_or_404(
            ArticleMedia.objects.select_related('article').filter(
                article__deleted_at__isnull=True,
            ),
            id=media_id,
            article_id=article_id,
        )

    @staticmethod
    def _refresh_article(article, request):
        if article.status == Article.StatusChoice.PUBLISHED:
            from apps.articles.services import ArticleService

            ArticleService.invalidate_feed_cache(article.language)
        article.refresh_from_db()
        return ArticleAdminSerializer(article, context={'request': request}).data

    @extend_schema(
        tags=['Admin Articles'],
        request=ArticleMediaUpdateSerializer,
        responses={200: ArticleAdminSerializer},
    )
    def patch(self, request, article_id, media_id):
        media = self._get_media(article_id, media_id)
        serializer = ArticleMediaUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if data.get('is_primary') is True:
            media.article.media_items.exclude(id=media.id).update(is_primary=False)
        for field, value in data.items():
            setattr(media, field, value)
        if data:
            media.save(update_fields=[*data.keys(), 'updated_at'])
        if media.is_primary:
            ArticleCreateSerializer._sync_primary_article_media(media.article)
        return Response(self._refresh_article(media.article, request))

    @extend_schema(tags=['Admin Articles'], responses={200: ArticleAdminSerializer})
    def delete(self, request, article_id, media_id):
        media = self._get_media(article_id, media_id)
        article = media.article
        was_primary = media.is_primary
        media.delete()
        if was_primary:
            replacement = article.media_items.order_by('sort_order', 'created_at', 'id').first()
            if replacement:
                replacement.is_primary = True
                replacement.save(update_fields=['is_primary', 'updated_at'])
                ArticleCreateSerializer._sync_primary_article_media(article)
        return Response(self._refresh_article(article, request))


class LiveNewsAdminListCreateView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Live News'],
        parameters=[
            OpenApiParameter(name='is_active', type=bool, required=False),
            OpenApiParameter(name='q', type=str, required=False),
            OpenApiParameter(name='cursor', type=str, required=False),
            OpenApiParameter(name='page_size', type=int, required=False),
        ],
        responses={200: LiveNewsSerializer(many=True)},
    )
    def get(self, request):
        queryset = LiveNews.objects.all().order_by('sort_order', '-created_at')
        is_active = request.query_params.get('is_active')
        q = (request.query_params.get('q') or '').strip()
        if is_active in {'true', 'false'}:
            queryset = queryset.filter(is_active=(is_active == 'true'))
        if q:
            queryset = queryset.filter(title__icontains=q)
        paginator = CursorPagination()
        paginator.ordering = 'sort_order'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = LiveNewsSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(tags=['Admin Live News'], request=LiveNewsSerializer, responses={201: LiveNewsSerializer})
    def post(self, request):
        serializer = LiveNewsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        live_news = serializer.save()
        return Response(LiveNewsSerializer(live_news).data, status=status.HTTP_201_CREATED)


class LiveNewsAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    def get_live_news(self, live_news_id):
        return get_object_or_404(LiveNews, id=live_news_id)

    @extend_schema(tags=['Admin Live News'], responses={200: LiveNewsSerializer})
    def get(self, request, live_news_id):
        return Response(LiveNewsSerializer(self.get_live_news(live_news_id)).data)

    @extend_schema(tags=['Admin Live News'], request=LiveNewsSerializer, responses={200: LiveNewsSerializer})
    def patch(self, request, live_news_id):
        live_news = self.get_live_news(live_news_id)
        serializer = LiveNewsSerializer(live_news, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        live_news = serializer.save()
        return Response(LiveNewsSerializer(live_news).data)

    @extend_schema(tags=['Admin Live News'], responses={204: None})
    def delete(self, request, live_news_id):
        live_news = self.get_live_news(live_news_id)
        live_news.is_active = False
        live_news.save(update_fields=['is_active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)

class NewsVideoAdminListCreateView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Videos'],
        description='List admin-managed videos and shorts. Use is_short=true to list shorts.',
        parameters=[
            OpenApiParameter(name='is_short', type=bool, required=False),
            OpenApiParameter(name='is_live', type=bool, required=False),
            OpenApiParameter(name='coverage_level', type=str, required=False, enum=['local', 'district', 'state', 'global']),
            OpenApiParameter(name='q', type=str, required=False),
            OpenApiParameter(name='cursor', type=str, required=False),
            OpenApiParameter(name='page_size', type=int, required=False),
        ],
        responses={200: AdminNewsVideoSerializer(many=True)},
    )
    def get(self, request):
        queryset = NewsVideo.objects.all().order_by('-published_at', '-created_at')
        is_short = request.query_params.get('is_short')
        is_live = request.query_params.get('is_live')
        coverage_level = request.query_params.get('coverage_level')
        q = (request.query_params.get('q') or '').strip()
        if is_short is not None:
            queryset = queryset.filter(is_short=str(is_short).lower() in {'1', 'true', 'yes'})
        if is_live is not None:
            queryset = queryset.filter(is_live=str(is_live).lower() in {'1', 'true', 'yes'})
        if coverage_level:
            normalized_coverage = str(coverage_level).strip().lower()
            if normalized_coverage not in {choice.value for choice in NewsVideo.CoverageLevel}:
                return Response({'detail': 'coverage_level must be one of: local, district, state, global.'}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(coverage_level=normalized_coverage)
        if q:
            queryset = queryset.filter(title__icontains=q)
        paginator = CursorPagination()
        paginator.ordering = '-published_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = AdminNewsVideoSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=['Admin Videos'],
        description=(
            'Create a video or short for the public video feeds. Send multipart/form-data '
            'with video_upload for direct upload, or JSON with youtube_url/video_url. Set is_short=true for shorts.'
        ),
        request=AdminNewsVideoSerializer,
        responses={201: AdminNewsVideoSerializer},
    )
    def post(self, request):
        serializer = AdminNewsVideoSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        video = serializer.save(channel_name=serializer.validated_data.get('channel_name') or 'VARADHI')
        from apps.articles import video_feed_cache

        video_feed_cache.invalidate_video_feed()
        if video.is_short:
            video_feed_cache.invalidate_shorts_feed()
        return Response(AdminNewsVideoSerializer(video, context={'request': request}).data, status=status.HTTP_201_CREATED)


class NewsVideoAdminDetailView(APIView):
    permission_classes = [IsArticleAdmin]

    def get_video(self, video_id):
        return get_object_or_404(NewsVideo.objects.all(), id=video_id)

    @extend_schema(tags=['Admin Videos'], responses={200: AdminNewsVideoSerializer})
    def get(self, request, video_id):
        return Response(AdminNewsVideoSerializer(self.get_video(video_id), context={'request': request}).data)

    @extend_schema(tags=['Admin Videos'], request=AdminNewsVideoSerializer, responses={200: AdminNewsVideoSerializer})
    def patch(self, request, video_id):
        video = self.get_video(video_id)
        serializer = AdminNewsVideoSerializer(video, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        video = serializer.save()
        from apps.articles import video_feed_cache

        video_feed_cache.invalidate_video_feed()
        video_feed_cache.invalidate_shorts_feed()
        return Response(AdminNewsVideoSerializer(video, context={'request': request}).data)

    @extend_schema(tags=['Admin Videos'], responses={204: None})
    def delete(self, request, video_id):
        video = self.get_video(video_id)
        was_short = bool(video.is_short)
        video.delete()
        from apps.articles import video_feed_cache

        video_feed_cache.invalidate_video_feed()
        if was_short:
            video_feed_cache.invalidate_shorts_feed()
        return Response(status=status.HTTP_204_NO_CONTENT)

class ArticleAdminActionView(APIView):
    permission_classes = [IsArticleAdmin]
    action = None

    @extend_schema(
        tags=['Admin Articles'],
        request=inline_serializer(
            name='ArticleAdminWorkflowActionRequest',
            fields={
                'notes': serializers.CharField(required=False, allow_blank=True),
            },
        ),
        responses={200: ArticleAdminSerializer},
        examples=[
            OpenApiExample('Workflow notes', value={'notes': 'Reviewed by editor.'}, request_only=True),
        ],
    )
    def post(self, request, article_id):
        try:
            article = Article.all_objects.get(id=article_id, deleted_at__isnull=True)
        except Article.DoesNotExist:
            return Response({'detail': 'Article not found.'}, status=status.HTTP_404_NOT_FOUND)

        notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
        try:
            updated = getattr(EditorialService, self.action)(article, actor=request.user, notes=notes)
        except ArticleWorkflowTransitionError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ArticleAdminSerializer(updated, context={'request': request}).data)


class ArticleAdminApproveView(ArticleAdminActionView):
    action = 'approve'


class ArticleAdminSubmitForReviewView(ArticleAdminActionView):
    action = 'submit_for_review'


class ArticleAdminRejectView(ArticleAdminActionView):
    action = 'reject'


class ArticleAdminPublishView(ArticleAdminActionView):
    action = 'publish'

    def post(self, request, article_id):
        try:
            article = Article.all_objects.get(id=article_id, deleted_at__isnull=True)
        except Article.DoesNotExist:
            return Response({'detail': 'Article not found.'}, status=status.HTTP_404_NOT_FOUND)

        if article.status in {Article.StatusChoice.DRAFT, Article.StatusChoice.SCHEDULED}:
            notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
            old_status = article.status
            article.status = Article.StatusChoice.PUBLISHED
            article.published_at = timezone.now()
            article.scheduled_at = None
            article.save(update_fields=['status', 'published_at', 'scheduled_at', 'updated_at'])
            ArticleWorkflowLog.objects.create(
                article=article,
                actor=request.user if getattr(request.user, 'is_authenticated', True) else None,
                action=ArticleWorkflowLog.Action.PUBLISH,
                old_status=old_status,
                new_status=Article.StatusChoice.PUBLISHED,
                notes=notes,
            )
            from apps.articles.services import ArticleService
            ArticleService.invalidate_feed_cache(article.language)

            return Response(ArticleAdminSerializer(article, context={'request': request}).data)

        return super().post(request, article_id)


class ArticleAdminArchiveView(ArticleAdminActionView):
    action = 'archive'


class ArticleAdminRestoreView(APIView):
    permission_classes = [IsArticleAdmin]

    @extend_schema(
        tags=['Admin Articles'],
        request=inline_serializer(
            name='ArticleAdminRestoreRequest',
            fields={'notes': serializers.CharField(required=False, allow_blank=True)},
        ),
        responses={200: ArticleAdminSerializer},
    )
    def post(self, request, article_id):
        try:
            article = Article.all_objects.get(id=article_id, deleted_at__isnull=True)
        except Article.DoesNotExist:
            return Response({'detail': 'Article not found.'}, status=status.HTTP_404_NOT_FOUND)

        if article.status != Article.StatusChoice.ARCHIVED:
            return Response(
                {'detail': 'Only archived articles can be restored.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        old_status = article.status
        notes = request.data.get('notes', '') if isinstance(request.data, dict) else ''
        article.status = Article.StatusChoice.PUBLISHED
        article.published_at = timezone.now()
        article.scheduled_at = None
        article.save(update_fields=['status', 'published_at', 'scheduled_at', 'updated_at'])
        ArticleWorkflowLog.objects.create(
            article=article,
            actor=request.user if getattr(request.user, 'is_authenticated', True) else None,
            action=ArticleWorkflowLog.Action.PUBLISH,
            old_status=old_status,
            new_status=Article.StatusChoice.PUBLISHED,
            notes=notes,
        )
        from apps.articles.services import ArticleService
        ArticleService.invalidate_feed_cache(article.language)
        return Response(ArticleAdminSerializer(article, context={'request': request}).data)

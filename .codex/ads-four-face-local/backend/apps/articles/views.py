"""
Article views.

FeedView         — GET /api/v1/articles/feed/
ArticleDetailView — GET /api/v1/articles/{slug}/
BlogListView     — GET /api/v1/articles/blogs/
LiveNewsListView — GET /api/v1/articles/live/
EPaperListView   — GET /api/v1/articles/epapers/
"""
import logging
import re
from django.core.cache import cache
from rest_framework.views import APIView
from apps.core.query_params import query_int
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle
from rest_framework import serializers
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from drf_spectacular.types import OpenApiTypes

from .pagination import VideoCursorPagination, ShortsCursorPagination
from apps.core.permissions import IsAdminUser, IsContributor
from apps.core.openapi import ERROR_RESPONSE_EXAMPLES, envelope_serializer, error_envelope_serializer, list_envelope_serializer, object_envelope_serializer
from apps.core.content_language import resolve_content_language
from .selectors import (
    get_feed_queryset, get_article_detail,
    get_featured_articles, get_published_blogs,
    get_active_live_news, get_recent_epapers,
    get_article_comments_queryset, get_public_article_for_comments,
)
from .serializers import (
    ArticleFeedSerializer, ArticleDetailSerializer,
    ArticleCreateSerializer, ArticleEditorialQueueSerializer, BlogSerializer,
    LiveNewsSerializer, EPaperSerializer, RecommendationDwellEventSerializer, RecommendationEventSerializer, RecommendationMetricsSerializer, TTSStatusSerializer,
)
from .serializers import (
    ArticleCommentCreateSerializer,
    ArticleCommentEditSerializer,
    ArticleCommentReportCreateSerializer,
    ArticleCommentReportSerializer,
    ArticleCommentSerializer,
    ArticleReportCreateSerializer,
    ArticleReportSerializer,
)
from .serializers import NewsVideoSerializer, ShortsVideoSerializer
from .serializers import RecommendationSerializer
from .serializers import TTSRequestSerializer, TTSSerializer
from .tasks import generate_tts_task
from .services.tts_service import get_tts_by_hash, _compute_hash
from .throttling import TTSRateThrottle
from .services import ArticleService
from .services.recommendation import get_recommendations_for_user
from .models import ArticleReport, ReadingHistory, NewsVideo, LiveNews, ArticleReaction
from ..core.utils.logging import structured_log
from .models import Article
from .services.reaction_service import ArticleReactionService, ReactionActor
from .services.comment_service import ArticleCommentService
from .video_location import (
    apply_video_local_scope as _apply_video_local_scope,
    video_cache_scope as _video_cache_scope,
    video_location_context as _video_location_context,
)
from apps.core.pagination import CursorPagination
from apps.core.throttles import GuestReportDeviceRateThrottle
logger = logging.getLogger(__name__)

FEED_CACHE_TTL = 60 * 5          # 5 min
FEATURED_CACHE_TTL = 60 * 10     # 10 min
ARTICLE_DETAIL_CACHE_TTL = 60 * 15  # 15 min
RECOMMENDATION_SESSION_PATTERN = re.compile(r'^[A-Za-z0-9_.:-]{8,128}$')



def _reaction_actor_for_read(request) -> ReactionActor | None:
    user = getattr(request, 'user', None)
    if user and getattr(user, 'is_authenticated', False):
        return ReactionActor(user=user, guest_actor_hash='')
    device_id = (request.headers.get('X-Device-ID') or '').strip()
    if not device_id:
        return None
    return ReactionActor(guest_actor_hash=ArticleReactionService.hash_guest_actor(device_id))


def _request_has_reaction_actor(request) -> bool:
    user = getattr(request, 'user', None)
    return bool((user and getattr(user, 'is_authenticated', False)) or (request.headers.get('X-Device-ID') or '').strip())


def _attach_my_reactions(articles, actor: ReactionActor | None) -> None:
    items = list(articles or [])
    for article in items:
        setattr(article, 'my_reaction', None)
    if not actor or not items:
        return
    qs = ArticleReaction.objects.filter(article_id__in=[item.id for item in items])
    if actor.user:
        qs = qs.filter(user=actor.user)
    else:
        qs = qs.filter(guest_actor_hash=actor.guest_actor_hash)
    reactions = {row.article_id: row.reaction_type for row in qs.only('article_id', 'reaction_type')}
    for article in items:
        setattr(article, 'my_reaction', reactions.get(article.id))

def _recommendation_actor(request, session_id):
    user = request.user if request.user.is_authenticated else None
    if user:
        return user, f'user:{getattr(user, "id", None)}', None
    session_id = (session_id or '').strip()
    if not session_id:
        return None, None, Response({'error': 'session_id required'}, status=400)
    if not RECOMMENDATION_SESSION_PATTERN.match(session_id):
        return None, None, Response({'error': 'invalid session_id'}, status=400)
    return None, session_id, None


class FeedView(APIView):
    """
    GET /api/v1/articles/feed/

    Query params:
      ?lang=en          — filter by language (default: en)
      ?category=sports  — filter by category slug
      ?cursor=<token>   — cursor for next/prev page
      ?page_size=20     — items per page (max 100)

    Caching strategy:
      Cache key includes language + category + cursor.
      Feed is invalidated on any article publish/unpublish.
      Authenticated users get bookmark annotations (NOT cached — per-user).
    """
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        description=(
            'Location-aware personalized feed. Ranking prioritizes district-level news first, then '
            'state-level (AP/Telangana), followed by regional (Andhra) and national/international content. '
            'Ingestion stores all valid articles; no hard filtering is performed at ingest time. '
            'Feed ranking uses `priority_score` computed during ingestion (location boosts, breaking status, '
            'trending categories, recency). Cache: unauthenticated requests are cached per region+page for a short TTL; '
            'caches are invalidated when articles are published/updated/deleted or when priority changes. '
            'Pagination uses cursor or page/page_size parameters; responses are paginated and include feed items in `results`.'
        ),
        parameters=[
            OpenApiParameter(
                name='lang',
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description='Language code for feed ordering',
                enum=['en', 'te', 'hi', 'ta'],
            ),
            OpenApiParameter(
                name='category',
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description='Category slug to filter feed',
                enum=['sports', 'technology', 'business', 'entertainment', 'health', 'science', 'politics', 'local', 'national'],
            ),
            OpenApiParameter(name='cursor', type=str, location=OpenApiParameter.QUERY, required=False, description='Cursor token for pagination'),
            OpenApiParameter(name='page_size', type=int, location=OpenApiParameter.QUERY, required=False, description='Page size for page-based pagination (max 100)'),
            OpenApiParameter(name='breaking', type=bool, location=OpenApiParameter.QUERY, required=False, description='When true, return only breaking articles'),
            OpenApiParameter(
                name='state',
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description=(
                    'State name, slug, or code for location-aware visibility and ranking. '
                    'This value is database-driven; look it up with GET /api/v1/locations/states/ '
                    'or GET /api/v1/locations/search/?q=<value>. Do not rely on Swagger sample values.'
                ),
            ),
            OpenApiParameter(
                name='district',
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description=(
                    'District name, slug, or code for location-aware visibility and ranking. '
                    'This value is database-driven; look it up with GET /api/v1/locations/districts/?state=<state> '
                    'or GET /api/v1/locations/search/?q=<value>. Do not rely on Swagger sample values.'
                ),
            ),
            OpenApiParameter(name='city', type=str, location=OpenApiParameter.QUERY, required=False, description='City name (alias for district)'),
            OpenApiParameter(name='village', type=str, location=OpenApiParameter.QUERY, required=False, description='Village name for guest/local ranking'),
            OpenApiParameter(name='subdistrict', type=str, location=OpenApiParameter.QUERY, required=False, description='Subdistrict/mandal name for guest/local ranking'),
            OpenApiParameter(name='scope', type=str, location=OpenApiParameter.QUERY, required=False, enum=['main', 'local'], description='main = broad ranked feed; local = strict location-filtered feed where supported by article location fields.'),
            OpenApiParameter(name='latitude', type=OpenApiTypes.FLOAT, location=OpenApiParameter.QUERY, required=False, description='User latitude for proximity-aware ranking'),
            OpenApiParameter(name='longitude', type=OpenApiTypes.FLOAT, location=OpenApiParameter.QUERY, required=False, description='User longitude for proximity-aware ranking'),
        ],
        responses={200: list_envelope_serializer('ArticleFeedEnvelope', ArticleFeedSerializer)},
        examples=[
            OpenApiExample(
                'Example request: Telangana Hyderabad',
                value='/api/v1/articles/feed/?state=Telangana&district=Hyderabad',
                request_only=True,
            ),
            OpenApiExample(
                'Example response (paginated)',
                value={
                    'results': [
                        {
                            'title': 'Hyderabad Metro Expansion',
                            'state': 'Telangana',
                            'district': 'Hyderabad',
                            'priority_score': 95,
                            'slug': 'hyderabad-metro-expansion',
                        }
                    ],
                    'next': None,
                    'previous': None,
                },
                response_only=True,
            ),
        ],
    )
    def get(self, request):
        language = resolve_content_language(request)
        category_slug = request.query_params.get('category', None)
        user = request.user if request.user.is_authenticated else None
        breaking_param = request.query_params.get('breaking')
        breaking = None
        if breaking_param is not None:
            breaking = str(breaking_param).strip().lower() in {'1', 'true', 'yes', 'y'}
        scope = request.query_params.get('scope', 'main')
        scope = scope if scope in {'main', 'local'} else 'main'

        reaction_actor = _reaction_actor_for_read(request)

        # Cache ONLY fully anonymous feeds. Actor-specific my_reaction must not leak through shared cache.
        should_cache = user is None and reaction_actor is None
        if should_cache:
            from . import feed_cache
            # Determine simple page/page_size for cache key; preserve cursor as token if provided
            cursor = request.query_params.get('cursor')
            page = query_int(request, 'page', 1, min_value=1) if request.query_params.get('page') else None
            page_size = query_int(request, 'page_size', 20, min_value=1, max_value=100)
            state = request.query_params.get('state') or request.query_params.get('region') or None
            city = request.query_params.get('city') or None
            district = request.query_params.get('district') or city or None
            village = request.query_params.get('village') or None
            subdistrict = request.query_params.get('subdistrict') or None
            cache_category = f'{category_slug or "all"}:breaking:{breaking_param}' if breaking_param is not None else category_slug
            if scope == 'local':
                cache_category = f'{cache_category or "all"}:scope:local'
            cached = feed_cache.get_cached_feed(
                state=state,
                district=district,
                city=city,
                village=village,
                subdistrict=subdistrict,
                page=(int(page) if page else None),
                page_size=page_size,
                lang=language,
                category=cache_category,
                cursor=cursor,
            )
            if cached is not None:
                return Response(cached)

        # Parse optional location params for personalized ordering
        state = request.query_params.get('state') or request.query_params.get('region') or None
        city = request.query_params.get('city') or None
        district = request.query_params.get('district') or city or None
        village = request.query_params.get('village') or None
        subdistrict = request.query_params.get('subdistrict') or None

        qs = get_feed_queryset(
            user=user,
            language=language,
            category_slug=category_slug,
            state=state,
            district=district,
            city=city,
            village=village,
            subdistrict=subdistrict,
            breaking=breaking,
            scope=scope,
        )

        use_ranked_order = scope == 'local'
        paginator = CursorPagination()
        if scope == 'local':
            paginator.ordering = ('-feed_score', '-published_at', '-created_at', '-id')
        elif use_ranked_order:
            paginator.ordering = (
                'freshness_priority',
                '-feed_score',
                '-published_at',
                '-created_at',
                '-id',
            )
        else:
            paginator.ordering = ('-published_at', '-created_at', '-id')
        page = paginator.paginate_queryset(qs, request)
        _attach_my_reactions(page, reaction_actor)
        serializer = ArticleFeedSerializer(page, many=True, context={'request': request})
        response = paginator.get_paginated_response(serializer.data)

        # Cache unauthenticated response
        if should_cache:
            try:
                from . import feed_cache
                # write into redis-backed feed cache
                state = request.query_params.get('state') or request.query_params.get('region') or None
                city = request.query_params.get('city') or None
                district = request.query_params.get('district') or city or None
                village = request.query_params.get('village') or None
                subdistrict = request.query_params.get('subdistrict') or None
                cursor = request.query_params.get('cursor')
                page = query_int(request, 'page', 1, min_value=1) if request.query_params.get('page') else None
                page_size = query_int(request, 'page_size', 20, min_value=1, max_value=100)
                cache_category = f'{category_slug or "all"}:breaking:{breaking_param}' if breaking_param is not None else category_slug
                if scope == 'local':
                    cache_category = f'{cache_category or "all"}:scope:local'
                feed_cache.set_cached_feed(
                    response.data,
                    state=state,
                    district=district,
                    city=city,
                    village=village,
                    subdistrict=subdistrict,
                    page=(int(page) if page else None),
                    page_size=page_size,
                    lang=language,
                    category=cache_category,
                    cursor=cursor,
                )
            except Exception:
                logger.warning('Primary feed cache write failed; using fallback cache', exc_info=True)
                # fallback to old cache
                cache.set(
                    f'feed:fallback:{language}:{category_slug or "all"}:{breaking_param or "any"}:{cursor or page or 1}',
                    response.data,
                    FEED_CACHE_TTL,
                )

        return response


class FeaturedArticlesView(APIView):
    """
    GET /api/v1/articles/featured/
    Top carousel articles. Cached for 10 min.
    """
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        parameters=[OpenApiParameter(name='lang', type=str, location=OpenApiParameter.QUERY, required=False)],
        responses={200: list_envelope_serializer('FeaturedArticlesEnvelope', ArticleFeedSerializer)},
    )
    def get(self, request):
        language = request.query_params.get('lang')
        if not language and request.user.is_authenticated:
            language = getattr(request.user, 'preferred_language', None)
        language = language or 'en'
        cache_key = f'featured:{language}'

        reaction_actor = _reaction_actor_for_read(request)
        if reaction_actor is None:
            cached = cache.get(cache_key)
            if cached:
                return Response(cached)

        articles = list(get_featured_articles(language=language))
        _attach_my_reactions(articles, reaction_actor)
        serializer = ArticleFeedSerializer(articles, many=True, context={'request': request})

        if reaction_actor is None:
            cache.set(cache_key, serializer.data, FEATURED_CACHE_TTL)
        return Response(serializer.data)


class ArticleDetailView(APIView):
    """
    GET /api/v1/articles/{slug}/

    Caching:
      Article content is cached for 15 min (key: article:detail:{slug}).
      View count increment is fire-and-forget to Redis — never blocks response.
    """
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        responses={200: object_envelope_serializer('ArticleDetailEnvelope', ArticleDetailSerializer)},
    )
    def get(self, request, slug):
        user = request.user if request.user.is_authenticated else None
        reaction_actor = _reaction_actor_for_read(request)

        # Authenticated/device requests bypass shared cache because my_reaction is actor-specific.
        if not user and reaction_actor is None:
            cache_key = f'article:detail:{slug}'
            cached = cache.get(cache_key)
            if cached:
                # Still increment view count even on cache hit
                # We'll extract article_id from cached data
                ArticleService.increment_view_count(cached.get('id', ''))
                return Response(cached)

        article = get_article_detail(slug=slug, user=user)
        if article is None:
            from rest_framework.exceptions import NotFound
            raise NotFound(f'Article "{slug}" not found.')

        # Async view count increment — never blocks API response
        ArticleService.increment_view_count(str(article.id))

        _attach_my_reactions([article], reaction_actor)
        serializer = ArticleDetailSerializer(article, context={'request': request})

        # Track reading history for authenticated users for recommendations
        try:
            if request.user.is_authenticated:
                ReadingHistory.objects.create(user=request.user, article=article)
                # Invalidate user recommendations cache to encourage fresh results
                try:
                    cache.delete(f'user_recommendations:{request.user.id}')
                except Exception:
                    logger.warning(
                        'Failed invalidating recommendation cache for user %s',
                        request.user.id,
                        exc_info=True,
                    )
        except Exception:
            logger.exception('Failed to record reading history for user %s article %s', getattr(request.user, 'id', None), article.id)

        if not user and reaction_actor is None:
            cache.set(f'article:detail:{slug}', serializer.data, ARTICLE_DETAIL_CACHE_TTL)

        return Response(serializer.data)



class ArticleReactionAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'article_reaction'

    reaction_response_schema = inline_serializer(
        name='ArticleReactionResponse',
        fields={
            'article_id': serializers.UUIDField(),
            'reaction_type': serializers.ChoiceField(choices=ArticleReaction.ReactionType.choices, allow_null=True),
            'my_reaction': serializers.ChoiceField(choices=ArticleReaction.ReactionType.choices, allow_null=True),
            'like_count': serializers.IntegerField(),
            'dislike_count': serializers.IntegerField(),
        },
    )
    reaction_response_envelope = envelope_serializer('ArticleReactionEnvelope', reaction_response_schema)
    error_response = error_envelope_serializer('ArticleReactionErrorEnvelope')
    device_id_parameter = OpenApiParameter(
        name='X-Device-ID',
        type=OpenApiTypes.STR,
        location=OpenApiParameter.HEADER,
        required=False,
        description='Required only for guest reactions. Authenticated JWT requests use the logged-in user instead.',
    )

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        description='Set the current actor reaction to like or dislike. Public endpoint: use JWT for logged-in users or X-Device-ID for guests.',
        parameters=[device_id_parameter],
        request=inline_serializer(
            name='ArticleReactionSetRequest',
            fields={'reaction_type': serializers.ChoiceField(choices=ArticleReaction.ReactionType.choices)},
        ),
        responses={
            200: reaction_response_envelope,
            400: OpenApiResponse(error_response, examples=[OpenApiExample('Validation Error', value=ERROR_RESPONSE_EXAMPLES[400])]),
            404: OpenApiResponse(error_response, examples=[OpenApiExample('Not Found', value=ERROR_RESPONSE_EXAMPLES[404])]),
            429: OpenApiResponse(error_response, examples=[OpenApiExample('Throttled', value=ERROR_RESPONSE_EXAMPLES[429])]),
            500: OpenApiResponse(error_response, examples=[OpenApiExample('Server Error', value=ERROR_RESPONSE_EXAMPLES[500])]),
        },
    )
    def put(self, request, article_id):
        reaction_type = request.data.get('reaction_type') if isinstance(request.data, dict) else None
        actor = ArticleReactionService.actor_from_request(request)
        payload = ArticleReactionService.set_reaction(
            article_id=str(article_id),
            actor=actor,
            reaction_type=reaction_type,
            request=request,
        )
        return Response(payload)

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        description='Remove the current actor reaction. Public endpoint: use JWT for logged-in users or X-Device-ID for guests.',
        parameters=[device_id_parameter],
        request=None,
        responses={
            200: reaction_response_envelope,
            400: OpenApiResponse(error_response, examples=[OpenApiExample('Validation Error', value=ERROR_RESPONSE_EXAMPLES[400])]),
            404: OpenApiResponse(error_response, examples=[OpenApiExample('Not Found', value=ERROR_RESPONSE_EXAMPLES[404])]),
            429: OpenApiResponse(error_response, examples=[OpenApiExample('Throttled', value=ERROR_RESPONSE_EXAMPLES[429])]),
            500: OpenApiResponse(error_response, examples=[OpenApiExample('Server Error', value=ERROR_RESPONSE_EXAMPLES[500])]),
        },
    )
    def delete(self, request, article_id):
        actor = ArticleReactionService.actor_from_request(request)
        payload = ArticleReactionService.remove_reaction(
            article_id=str(article_id),
            actor=actor,
            request=request,
        )
        return Response(payload)


class ArticleReportAPIView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle, GuestReportDeviceRateThrottle]
    throttle_scope = 'article_comment_report'

    @extend_schema(
        tags=['Feed & Articles'],
        description='Report a published desk article. One report per user or guest device per article.',
        request=ArticleReportCreateSerializer,
        responses={
            201: object_envelope_serializer('ArticleReportCreateEnvelope', ArticleReportSerializer),
            400: error_envelope_serializer('ArticleReportValidationErrorEnvelope'),
            401: error_envelope_serializer('ArticleReportAuthErrorEnvelope'),
            404: error_envelope_serializer('ArticleReportNotFoundEnvelope'),
            429: error_envelope_serializer('ArticleReportThrottleEnvelope'),
        },
    )
    def post(self, request, article_id):
        serializer = ArticleReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user if request.user and request.user.is_authenticated else None
        guest_actor_hash = ''
        if not user:
            device_id = (request.headers.get('X-Device-ID') or '').strip()
            if not device_id:
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'device_id': 'X-Device-ID is required for guest reports.'})
            guest_actor_hash = ArticleReactionService.hash_guest_actor(device_id)
        try:
            article = Article.objects.get(
                id=article_id,
                status=Article.StatusChoice.PUBLISHED,
                deleted_at__isnull=True,
                published_at__isnull=False,
            )
        except Article.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound('Article not found.')

        lookup = {'article': article}
        if user:
            lookup['reporter'] = user
        else:
            lookup['guest_actor_hash'] = guest_actor_hash
        report, created = ArticleReport.objects.get_or_create(
            **lookup,
            defaults={
                'reporter': user,
                'guest_actor_hash': guest_actor_hash,
                'reason': serializer.validated_data['reason'],
                'notes': serializer.validated_data.get('notes', ''),
            },
        )
        if not created:
            from rest_framework.exceptions import ValidationError
            actor_label = 'user' if user else 'device'
            raise ValidationError({'detail': f'Article already reported by this {actor_label}.'})
        return Response(ArticleReportSerializer(report).data, status=201)


class ArticleCommentListCreateAPIView(APIView):
    permission_classes = [AllowAny]
    pagination_class = CursorPagination

    comment_create_throttle_scope = 'article_comment_create'

    @extend_schema(
        auth=[],
        tags=['Article Comments'],
        parameters=[
            OpenApiParameter(name='cursor', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='page_size', type=int, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={200: list_envelope_serializer('ArticleCommentsEnvelope', ArticleCommentSerializer)},
    )
    def get(self, request, article_id):
        article = get_public_article_for_comments(str(article_id))
        if not article:
            from rest_framework.exceptions import NotFound
            raise NotFound('Article not found.')
        queryset = get_article_comments_queryset(str(article_id), user=request.user)
        paginator = self.pagination_class()
        paginator.ordering = ('-created_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = ArticleCommentSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=['Article Comments'],
        description='Create a top-level comment or one-level reply. JWT required. New normal-user comments return immediately as pending author-only comments.',
        request=ArticleCommentCreateSerializer,
        responses={
            201: object_envelope_serializer('ArticleCommentCreateEnvelope', ArticleCommentSerializer),
            400: error_envelope_serializer('ArticleCommentCreateValidationErrorEnvelope'),
            401: error_envelope_serializer('ArticleCommentCreateAuthErrorEnvelope'),
            404: error_envelope_serializer('ArticleCommentCreateNotFoundEnvelope'),
            429: error_envelope_serializer('ArticleCommentCreateThrottleEnvelope'),
        },
    )
    def post(self, request, article_id):
        serializer = ArticleCommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comment = ArticleCommentService.create_comment(
            article_id=str(article_id),
            author=request.user,
            content=serializer.validated_data['content'],
            parent_id=serializer.validated_data.get('parent_id'),
            request=request,
        )
        return Response(ArticleCommentSerializer(comment, context={'request': request}).data, status=201)

    def get_throttles(self):
        if getattr(self, 'request', None) and self.request.method == 'POST':
            self.throttle_scope = self.comment_create_throttle_scope
            return [ScopedRateThrottle()]
        return super().get_throttles()


class ArticleCommentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'article_comment_edit'

    @extend_schema(
        tags=['Article Comments'],
        description='Edit an owned comment. Editing a published comment moves it back to pending and removes it from public visibility.',
        request=ArticleCommentEditSerializer,
        responses={
            200: object_envelope_serializer('ArticleCommentEditEnvelope', ArticleCommentSerializer),
            400: error_envelope_serializer('ArticleCommentEditValidationErrorEnvelope'),
            401: error_envelope_serializer('ArticleCommentEditAuthErrorEnvelope'),
            403: error_envelope_serializer('ArticleCommentEditPermissionErrorEnvelope'),
            404: error_envelope_serializer('ArticleCommentEditNotFoundEnvelope'),
            429: error_envelope_serializer('ArticleCommentEditThrottleEnvelope'),
        },
    )
    def patch(self, request, comment_id):
        serializer = ArticleCommentEditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comment = ArticleCommentService.edit_comment(
            comment_id=str(comment_id),
            actor=request.user,
            content=serializer.validated_data['content'],
            request=request,
        )
        return Response(ArticleCommentSerializer(comment, context={'request': request}).data)

    @extend_schema(
        tags=['Article Comments'],
        description='Soft-delete an owned comment. Admin users may also delete through this endpoint.',
        request=None,
        responses={
            200: object_envelope_serializer('ArticleCommentDeleteEnvelope', ArticleCommentSerializer),
            401: error_envelope_serializer('ArticleCommentDeleteAuthErrorEnvelope'),
            403: error_envelope_serializer('ArticleCommentDeletePermissionErrorEnvelope'),
            404: error_envelope_serializer('ArticleCommentDeleteNotFoundEnvelope'),
            429: error_envelope_serializer('ArticleCommentDeleteThrottleEnvelope'),
        },
    )
    def delete(self, request, comment_id):
        comment = ArticleCommentService.delete_comment(
            comment_id=str(comment_id),
            actor=request.user,
            reason='deleted by user',
            request=request,
        )
        return Response(ArticleCommentSerializer(comment, context={'request': request}).data)


class ArticleCommentReportAPIView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'article_comment_report'

    @extend_schema(
        tags=['Article Comments'],
        request=ArticleCommentReportCreateSerializer,
        responses={
            201: object_envelope_serializer('ArticleCommentReportEnvelope', ArticleCommentReportSerializer),
            200: object_envelope_serializer('ArticleCommentReportExistingEnvelope', ArticleCommentReportSerializer),
            400: error_envelope_serializer('ArticleCommentReportValidationErrorEnvelope'),
            401: error_envelope_serializer('ArticleCommentReportAuthErrorEnvelope'),
            404: error_envelope_serializer('ArticleCommentReportNotFoundEnvelope'),
            429: error_envelope_serializer('ArticleCommentReportThrottleEnvelope'),
        },
    )
    def post(self, request, comment_id):
        serializer = ArticleCommentReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report, created = ArticleCommentService.report_comment(
            comment_id=str(comment_id),
            reporter=request.user,
            reason=serializer.validated_data['reason'],
            notes=serializer.validated_data.get('notes', ''),
            request=request,
        )
        return Response(
            ArticleCommentReportSerializer(report).data,
            status=201 if created else 200,
        )

class ArticleCreateView(APIView):
    """
    POST /api/v1/articles/
    Contributor or admin only.
    """
    permission_classes = [IsContributor]

    @extend_schema(
        tags=['Feed & Articles'],
        request=ArticleCreateSerializer,
        responses={201: ArticleDetailSerializer},
        examples=[
            OpenApiExample(
                'Article Create Request',
                value={
                    'title': 'Election Results 2026',
                    'summary': 'Quick overview of national results.',
                    'content': 'Long form article content...',
                    'thumbnail_url': 'https://cdn.example.com/articles/election-results.jpg',
                    'thumbnail_upload': '<image file; multipart/form-data only>',
                    'category': '2d35a2f8-0e71-45c0-a2d1-fec74ec1b7ff',
                    'language': 'en',
                    'status': 'scheduled',
                    'scheduled_at': '2026-04-24T10:00:00Z',
                    'is_featured': False,
                    'is_breaking': True,
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = ArticleCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        article = serializer.save(author=request.user)

        if article.status == 'published':
            ArticleService.invalidate_feed_cache(article.language)

        return Response(
            ArticleDetailSerializer(article, context={'request': request}).data,
            status=201,
        )


class EditorialQueueView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Editorial'],
        parameters=[
            OpenApiParameter(name='status', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='author', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='created_at', type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={200: ArticleEditorialQueueSerializer(many=True)},
    )
    def get(self, request):
        qs = Article.all_objects.select_related('author', 'category').filter(deleted_at__isnull=True)
        status_param = request.query_params.get('status')
        author_param = request.query_params.get('author')
        created_at = request.query_params.get('created_at')

        if status_param:
            qs = qs.filter(status=status_param)
        if author_param:
            qs = qs.filter(author_id=author_param)
        if created_at:
            qs = qs.filter(created_at__date=created_at)

        qs = qs.order_by('-created_at', '-id')
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(qs, request)
        serializer = ArticleEditorialQueueSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class BlogListView(APIView):
    """GET /api/v1/articles/blogs/"""
    permission_classes = [AllowAny]

    @extend_schema(auth=[], tags=['Blogs'], responses={200: list_envelope_serializer('BlogListEnvelope', BlogSerializer)})
    def get(self, request):
        blogs = get_published_blogs()
        serializer = BlogSerializer(blogs, many=True)
        return Response(serializer.data)


class LiveNewsListView(APIView):
    """GET /api/v1/articles/live/"""
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Live News'],
        parameters=[OpenApiParameter('lang', str, required=False, description='Language code or all.')],
        responses={200: list_envelope_serializer('LiveNewsListEnvelope', LiveNewsSerializer)},
    )
    def get(self, request):
        live_streams = get_active_live_news(resolve_content_language(request))
        serializer = LiveNewsSerializer(live_streams, many=True)
        return Response(serializer.data)


class LiveChannelInfoView(APIView):
    """GET /api/v1/live/channel-info/"""
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Live News'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Configured YouTube channel and live stream status.')},
    )
    def get(self, request):
        from django.conf import settings

        channel_id = (getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
        channel_name = (getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_NAME', '') or '').strip()
        enabled = bool(getattr(settings, 'ENABLE_CLIENT_YOUTUBE_ONLY', True))

        qs = LiveNews.objects.all()
        if channel_name:
            qs = qs.filter(channel_name=channel_name)
        active_live_count = qs.filter(is_active=True).count()
        latest = qs.order_by('-updated_at').first()

        return Response({
            'channel_id': channel_id,
            'channel_name': channel_name,
            'enabled': enabled,
            'last_poll': latest.updated_at if latest else None,
            'active_live_count': active_live_count,
        })


class EPaperListView(APIView):
    """GET /api/v1/articles/epapers/"""
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['E-Paper'],
        parameters=[OpenApiParameter(name='lang', type=str, location=OpenApiParameter.QUERY, required=False)],
        responses={200: list_envelope_serializer('EPaperListEnvelope', EPaperSerializer)},
    )
    def get(self, request):
        language = request.query_params.get('lang', 'en')
        epapers = get_recent_epapers(language=language)
        serializer = EPaperSerializer(epapers, many=True)
        return Response(serializer.data)



class VideoFeedView(GenericAPIView):
    """Unified smart video feed: NewsVideo paginated by cursor.

    Live items are prepended to the first page only (live-first priority).
    """
    permission_classes = [AllowAny]
    pagination_class = VideoCursorPagination
    serializer_class = NewsVideoSerializer
    filter_backends = []

    def get_queryset(self):
        return NewsVideo.objects.all().order_by('-video_priority', '-published_at', '-id')

    @extend_schema(
        auth=[],
        tags=['Videos'],
        parameters=[
            OpenApiParameter(name='lang', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='scope', type=str, location=OpenApiParameter.QUERY, required=False, enum=['main', 'local']),
            OpenApiParameter(name='state', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='district', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='city', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='subdistrict', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='village', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='cursor', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='page_size', type=int, location=OpenApiParameter.QUERY, required=False),
        ],
        description=(
            'Cursor-paginated video feed. On the first page, active live items may be '
            'prepended. When `is_live=true`, model-only metrics such as duration_seconds, '
            'concurrent_viewers, likes_count, views_count, state, language, created_at, '
            'and updated_at may be omitted.'
        ),
        responses={
            200: envelope_serializer(
                'VideoFeedEnvelope',
                inline_serializer(
                    name='VideoFeedItem',
                    fields={
                        'id': serializers.CharField(),
                        'created_at': serializers.DateTimeField(required=False, allow_null=True),
                        'updated_at': serializers.DateTimeField(required=False, allow_null=True),
                        'title': serializers.CharField(),
                        'youtube_video_id': serializers.CharField(allow_blank=True),
                        'youtube_url': serializers.URLField(),
                        'video_url': serializers.CharField(required=False, allow_blank=True),
                        'thumbnail_url': serializers.CharField(allow_blank=True),
                        'description': serializers.CharField(required=False, allow_blank=True),
                        'channel_name': serializers.CharField(required=False, allow_blank=True),
                        'published_at': serializers.DateTimeField(required=False, allow_null=True),
                        'is_live': serializers.BooleanField(),
                        'is_trending': serializers.BooleanField(required=False),
                        'is_breaking': serializers.BooleanField(required=False),
                        'is_short': serializers.BooleanField(required=False),
                        'video_priority': serializers.IntegerField(required=False),
                        'state': serializers.CharField(required=False, allow_null=True, allow_blank=True),
                        'district': serializers.CharField(required=False, allow_blank=True),
                        'city': serializers.CharField(required=False, allow_blank=True),
                        'subdistrict': serializers.CharField(required=False, allow_blank=True),
                        'village': serializers.CharField(required=False, allow_blank=True),
                        'location_tags': serializers.ListField(required=False),
                        'coverage_level': serializers.CharField(required=False, allow_blank=True),
                        'language': serializers.CharField(required=False, allow_blank=True),
                        'views_count': serializers.IntegerField(required=False),
                        'likes_count': serializers.IntegerField(required=False),
                        'concurrent_viewers': serializers.IntegerField(required=False),
                        'duration_seconds': serializers.IntegerField(required=False),
                    },
                    many=True,
                ),
            )
        },
    )
    def get(self, request):
        from .models import LiveNews
        from . import video_feed_cache

        # caching for unauthenticated
        lang = request.query_params.get('lang', '')
        cursor = request.query_params.get('cursor')
        page_size = query_int(request, 'page_size', 20, min_value=1, max_value=100)
        location = _video_location_context(request)
        cache_lang = _video_cache_scope(f'videos:{lang or "all"}', location)

        cached = None
        try:
            cached = video_feed_cache.get_cached_video_feed(lang=cache_lang, cursor=cursor, page_size=page_size)
        except Exception:
            logger.warning('Video feed cache read failed', exc_info=True)
            cached = None
        if cached is not None:
            try:
                from apps.core.metrics import video_feed_cache_hits_total
                video_feed_cache_hits_total.inc()
            except Exception:
                pass
            return Response(cached)

        paginator = self.pagination_class()
        qs = _apply_video_local_scope(self.get_queryset(), location)
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = self.get_serializer(page, many=True, context={'request': request})

        # prepend live streams on the first cursor (no cursor param)
        results = []
        if not cursor and (location.get('scope') or 'main').strip().lower() != 'local':
            live_qs = LiveNews.objects.filter(is_active=True).order_by('sort_order').only('title', 'youtube_video_id', 'youtube_url', 'thumbnail_url', 'description', 'channel_name', 'created_at')
            for ln in live_qs:
                results.append({
                    'id': str(ln.id), 'title': ln.title, 'youtube_video_id': ln.youtube_video_id, 'youtube_url': ln.youtube_url,
                    'thumbnail_url': ln.thumbnail_url, 'description': getattr(ln, 'description', ''), 'channel_name': ln.channel_name,
                    'published_at': getattr(ln, 'created_at', None), 'is_live': True, 'is_trending': False, 'is_breaking': False,
                    'video_priority': 1000,
                })

        # append paginated videos, dedupe by youtube_video_id
        seen = set([r.get('youtube_video_id') for r in results if r.get('youtube_video_id')])
        for item in serializer.data:
            if item.get('youtube_video_id') and item.get('youtube_video_id') in seen:
                continue
            results.append(item)

        resp = {'results': results, 'next': paginator.get_next_link(), 'previous': paginator.get_previous_link()}

        try:
            video_feed_cache.set_cached_video_feed(resp, lang=cache_lang, cursor=cursor, page_size=page_size)
        except Exception:
            logger.warning('Video feed cache write failed', exc_info=True)
            try:
                from apps.core.metrics import video_feed_cache_misses_total
                video_feed_cache_misses_total.inc()
            except Exception:
                pass

        return Response(resp)


class ShortsFeedView(GenericAPIView):
    """Reels/Shorts feed - only short-form videos."""
    permission_classes = [AllowAny]
    pagination_class = ShortsCursorPagination
    serializer_class = ShortsVideoSerializer
    filter_backends = []

    def get_queryset(self):
        return NewsVideo.objects.filter(is_short=True, language='te').order_by('-published_at', '-video_priority', '-id')

    @extend_schema(
        auth=[],
        tags=['Videos'],
        parameters=[
            OpenApiParameter(name='lang', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='scope', type=str, location=OpenApiParameter.QUERY, required=False, enum=['main', 'local']),
            OpenApiParameter(name='state', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='district', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='city', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='subdistrict', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='village', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='cursor', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='page_size', type=int, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={200: list_envelope_serializer('ShortsFeedEnvelope', ShortsVideoSerializer)},
    )
    def get(self, request):
        from . import video_feed_cache
        lang = request.query_params.get('lang', '')
        cursor = request.query_params.get('cursor')
        page_size = query_int(request, 'page_size', 20, min_value=1, max_value=100)
        location = _video_location_context(request)
        cache_lang = _video_cache_scope(f'shorts:{lang or "all"}', location)

        cached = None
        try:
            cached = video_feed_cache.get_cached_video_feed(lang=cache_lang, cursor=cursor, page_size=page_size)
        except Exception:
            logger.warning('Shorts feed cache read failed', exc_info=True)
            cached = None
        if cached is not None:
            return Response(cached)

        paginator = self.pagination_class()
        qs = _apply_video_local_scope(self.get_queryset(), location)
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = self.get_serializer(page, many=True, context={'request': request})
        resp = {'results': serializer.data, 'next': paginator.get_next_link(), 'previous': paginator.get_previous_link()}

        try:
            video_feed_cache.set_cached_video_feed(resp, lang=cache_lang, cursor=cursor, page_size=page_size)
        except Exception:
            logger.warning('Shorts feed cache write failed', exc_info=True)

        try:
            from apps.core.metrics import SHORTS_DETECTED_TOTAL
            # metric increment happens on detection via signals; keep try/except
        except Exception:
            pass

        # structured log for feed served
        try:
            structured_log('info', 'shorts_feed_served', lang=lang, cursor=cursor, page_size=page_size)
        except Exception:
            pass

        return Response(resp)


class RecommendationsAPIView(GenericAPIView):
    """GET /api/v1/articles/recommendations/

    Returns personalized recommendations for authenticated users. Anonymous users
    receive trending articles.
    """
    permission_classes = [AllowAny]

    queryset = Article.objects.none()
    serializer_class = RecommendationSerializer
    pagination_class = None
    filter_backends = []

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        parameters=[
            OpenApiParameter(name='limit', type=int, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='lang', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='state', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='district', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='city', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='village', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='subdistrict', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='category', type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={200: list_envelope_serializer('RecommendationsEnvelope', RecommendationSerializer)},
    )
    def get(self, request):
        limit = query_int(request, 'limit', 10)
        limit = min(50, max(1, limit))
        user = request.user if request.user.is_authenticated else None
        if user:
            articles = get_recommendations_for_user(user, limit=limit)
            reaction_actor = _reaction_actor_for_read(request)
            _attach_my_reactions(articles, reaction_actor)
            try:
                from apps.bookmarks.models import Bookmark
                bookmarked_ids = set(
                    Bookmark.objects.filter(user=user, article__in=articles)
                    .values_list('article_id', flat=True)
                )
                for article in articles:
                    article.is_bookmarked = article.id in bookmarked_ids
            except Exception:
                pass
        else:
            language = request.query_params.get('lang') or 'en'
            articles = list(
                get_feed_queryset(
                    user=None,
                    language=language,
                    category_slug=request.query_params.get('category'),
                    state=request.query_params.get('state'),
                    district=request.query_params.get('district') or request.query_params.get('city'),
                    city=request.query_params.get('city'),
                    village=request.query_params.get('village'),
                    subdistrict=request.query_params.get('subdistrict'),
                )[:limit]
            )
            reaction_actor = _reaction_actor_for_read(request)
            _attach_my_reactions(articles, reaction_actor)
        tts_by_article_id = {}
        try:
            from .models import TTSCache
            article_ids = [article.id for article in articles]
            for tts in TTSCache.objects.filter(
                content_type='article',
                object_id__in=article_ids,
                status='success',
            ).order_by('object_id', '-created_at'):
                tts_by_article_id.setdefault(tts.object_id, tts)
        except Exception:
            tts_by_article_id = {}
        serializer = RecommendationSerializer(
            articles,
            many=True,
            context={'request': request, 'tts_by_article_id': tts_by_article_id},
        )
        return Response(serializer.data)


class RecommendationImpressionAPIView(GenericAPIView):
    """POST /api/v1/articles/recommendation/impression/

    Body: { "article_id": "<uuid>", "session_id": "<optional>" }
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'recommendation_tracking'
    serializer_class = RecommendationEventSerializer

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        request=RecommendationEventSerializer,
        responses={
            200: inline_serializer(
                name='RecommendationEventResponse',
                fields={'status': serializers.CharField()},
            ),
            400: inline_serializer(
                name='RecommendationEventErrorResponse',
                fields={'error': serializers.CharField()},
            ),
            429: inline_serializer(
                name='RecommendationEventRateLimitResponse',
                fields={'error': serializers.CharField()},
            ),
        },
    )
    def post(self, request):
        data = request.data
        article_id = data.get('article_id')
        session_id = data.get('session_id')
        user, actor, error_response = _recommendation_actor(request, session_id)
        if error_response is not None:
            return error_response
        if not article_id:
            return Response({'error': 'article_id required'}, status=400)

        try:
            from django.core.cache import cache
            # dedupe per-session/user per day
            seen_key = f'rec:seen:impr:{article_id}:{actor}'
            added = cache.add(seen_key, 1, 60 * 60 * 24)
            if not added:
                return Response({'status': 'duplicate'}, status=200)

            # rate limit per actor
            rate_key = f'rec:rate:{actor}'
            try:
                count = cache.incr(rate_key)
            except Exception:
                cache.add(rate_key, 1, 60)
                count = cache.get(rate_key) or 1
            if int(count) > 500:
                return Response({'error': 'rate_limited'}, status=429)

            key = f'rec:impr:article:{article_id}'
            try:
                cache.incr(key)
            except Exception:
                cache.set(key, (cache.get(key) or 0) + 1)

            structured_log('info', 'recommendation_impression', article_id=str(article_id), user_id=getattr(user, 'id', None), session_id=session_id)
        except Exception:
            logger.exception('Failed recording impression for %s', article_id)
            return Response({'status': 'error'}, status=500)

        return Response({'status': 'ok'})


class RecommendationClickAPIView(GenericAPIView):
    """POST /api/v1/articles/recommendation/click/

    Body: { "article_id": "<uuid>", "session_id": "<optional>" }
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'recommendation_tracking'
    serializer_class = RecommendationEventSerializer

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        request=RecommendationEventSerializer,
        responses={
            200: inline_serializer(
                name='RecommendationClickResponse',
                fields={'status': serializers.CharField()},
            ),
            400: inline_serializer(
                name='RecommendationClickErrorResponse',
                fields={'error': serializers.CharField()},
            ),
            429: inline_serializer(
                name='RecommendationClickRateLimitResponse',
                fields={'error': serializers.CharField()},
            ),
        },
    )
    def post(self, request):
        data = request.data
        article_id = data.get('article_id')
        session_id = data.get('session_id')
        user, actor, error_response = _recommendation_actor(request, session_id)
        if error_response is not None:
            return error_response
        if not article_id:
            return Response({'error': 'article_id required'}, status=400)

        try:
            from django.core.cache import cache
            seen_key = f'rec:seen:click:{article_id}:{actor}'
            added = cache.add(seen_key, 1, 60 * 60 * 24)
            if not added:
                return Response({'status': 'duplicate'}, status=200)

            # rate limit clicks
            rate_key = f'rec:rate_click:{actor}'
            try:
                count = cache.incr(rate_key)
            except Exception:
                cache.add(rate_key, 1, 60)
                count = cache.get(rate_key) or 1
            if int(count) > 200:
                return Response({'error': 'rate_limited'}, status=429)

            key = f'rec:click:article:{article_id}'
            try:
                cache.incr(key)
            except Exception:
                cache.set(key, (cache.get(key) or 0) + 1)

            structured_log('info', 'recommendation_click', article_id=str(article_id), user_id=getattr(user, 'id', None), session_id=session_id)
        except Exception:
            logger.exception('Failed recording click for %s', article_id)
            return Response({'status': 'error'}, status=500)

        return Response({'status': 'ok'})


class RecommendationDwellAPIView(GenericAPIView):
    """POST /api/v1/articles/recommendation/dwell/

    Body: { "article_id": "<uuid>", "seconds": 12 }
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'recommendation_tracking'
    serializer_class = RecommendationDwellEventSerializer

    @extend_schema(
        auth=[],
        tags=['Feed & Articles'],
        request=RecommendationDwellEventSerializer,
        responses={
            200: inline_serializer(
                name='RecommendationDwellResponse',
                fields={'status': serializers.CharField()},
            ),
            400: inline_serializer(
                name='RecommendationDwellErrorResponse',
                fields={'error': serializers.CharField()},
            ),
            429: inline_serializer(
                name='RecommendationDwellRateLimitResponse',
                fields={'error': serializers.CharField()},
            ),
        },
    )
    def post(self, request):
        data = request.data
        article_id = data.get('article_id')
        seconds = int(data.get('seconds', 0) or 0)
        user, actor, error_response = _recommendation_actor(request, data.get('session_id'))
        if error_response is not None:
            return error_response
        if not article_id or seconds <= 0:
            return Response({'error': 'article_id and positive seconds required'}, status=400)

        try:
            from django.core.cache import cache
            # dedupe dwell reports too-frequent against the same actor to prevent spam
            seen_key = f'rec:seen:dwell:{article_id}:{actor}:{int(seconds)}'
            added = cache.add(seen_key, 1, 10)
            if not added:
                return Response({'status': 'duplicate'}, status=200)

            key = f'rec:dwell:article:{article_id}'
            try:
                # if cache backend supports incr with delta
                cache.incr(key, seconds)
            except Exception:
                cache.set(key, (cache.get(key) or 0) + seconds)

            structured_log('info', 'recommendation_dwell', article_id=str(article_id), user_id=getattr(user, 'id', None), seconds=seconds)
        except Exception:
            logger.exception('Failed recording dwell for %s', article_id)
            return Response({'status': 'error'}, status=500)

        return Response({'status': 'ok'})


class RecommendationMetricsAPIView(GenericAPIView):
    """GET /api/v1/articles/recommendation-metrics/

    Query params: article_id (optional), top (optional)
    Returns impressions, clicks, dwell_seconds and CTR from Redis and persisted DB (today).
    """
    permission_classes = [IsAdminUser]
    serializer_class = RecommendationMetricsSerializer

    def get(self, request):
        article_id = request.query_params.get('article_id')
        top = query_int(request, 'top', 0, min_value=0, max_value=100)
        from django.core.cache import cache
        from apps.articles.models import RecommendationStats
        results = []

        def read_for_id(aid):
            imp = int(cache.get(f'rec:impr:article:{aid}') or 0)
            clk = int(cache.get(f'rec:click:article:{aid}') or 0)
            dwell = int(cache.get(f'rec:dwell:article:{aid}') or 0)
            # today's persisted
            from datetime import date
            today = date.today()
            try:
                stat = RecommendationStats.objects.filter(date=today, article_id=aid).first()
                p_imp = stat.impressions if stat else 0
                p_clk = stat.clicks if stat else 0
                p_dwell = stat.dwell_seconds if stat else 0
            except Exception:
                p_imp = p_clk = p_dwell = 0
            total_imp = int(imp) + int(p_imp)
            total_clk = int(clk) + int(p_clk)
            total_dwell = int(dwell) + int(p_dwell)
            ctr = (total_clk / total_imp) if total_imp > 0 else 0.0
            # compute quality score relative to article read time
            try:
                article = Article.objects.get(id=aid)
                read_time_seconds = max(1, (article.read_time_minutes or 0) * 60)
            except Exception:
                read_time_seconds = 60
            quality_score = float(total_dwell) / float(read_time_seconds) if read_time_seconds > 0 else 0.0
            return {
                'article_id': str(aid),
                'impressions_redis': int(imp),
                'clicks_redis': int(clk),
                'dwell_seconds_redis': int(dwell),
                'impressions_db': int(p_imp),
                'clicks_db': int(p_clk),
                'dwell_seconds_db': int(p_dwell),
                'ctr': float(ctr),
                'quality_score': float(quality_score),
            }

        try:
            if article_id:
                results = read_for_id(article_id)
                return Response(results)

            if top > 0:
                # naive scan through recent articles by published date — pick top N to report
                qs = Article.objects.filter(status=Article.StatusChoice.PUBLISHED).order_by('-published_at')[:top]
                results = [read_for_id(str(a.id)) for a in qs]
                return Response(results)

            return Response({'error': 'article_id or top required'}, status=400)
        except Exception:
            logger.exception('Failed reading recommendation metrics')
            return Response({'status': 'error'}, status=500)


class TTSAPIView(GenericAPIView):
    """POST /api/v1/articles/tts/ — generate TTS MP3 for provided text.

    Request body:
        - content: text to synthesize (required)
        - language: language code (default: en)
        - object_type: optional 'article'|'blog'
        - object_id: optional UUID of related object

    Returns TTS cache record with public file URL.
    """
    permission_classes = [AllowAny]
    throttle_classes = [TTSRateThrottle]
    throttle_scope = 'tts'
    serializer_class = TTSRequestSerializer

    @extend_schema(
        auth=[],
        tags=['TTS'],
        request=TTSRequestSerializer,
        responses={
            201: TTSSerializer,
            202: inline_serializer(
                name='TTSTaskQueuedResponse',
                fields={
                    'task_id': serializers.CharField(),
                    'status_url': serializers.URLField(),
                    'queue': serializers.CharField(),
                },
            ),
        },
    )
    def post(self, request):
        serializer = TTSRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        content = data['content']
        language = data.get('language', 'en')
        force = bool(request.query_params.get('force_regenerate') or data.get('force_regenerate', False))

        # Compute content hash and check cache first
        content_hash = _compute_hash(content)
        cached = get_tts_by_hash(content_hash)
        if cached:
            # Backward compatible behavior: return 201 with TTS meta
            logger.info('TTS API cache hit for hash %s (user=%s)', content_hash, getattr(request.user, 'id', None))
            return Response(TTSSerializer(cached, context={'request': request}).data, status=201)

        # Not cached — enqueue Celery task and return 202 with task id
        # increment cache miss metric
        try:
            from django.core.cache import cache
            cache.incr('tts:stats:cache_misses')
        except Exception:
            try:
                from django.core.cache import cache
                cache.set('tts:stats:cache_misses', 1)
            except Exception:
                pass

        logger.info('TTS API cache miss for hash %s — enqueueing task (user=%s)', content_hash, getattr(request.user, 'id', None))

        # Determine queue: high_priority for articles or forced regeneration
        queue = 'high_priority' if (force or data.get('object_type') == 'article') else 'default'

        # Propagate request_id for tracing
        request_id = request.headers.get('X-Request-ID') or request.META.get('HTTP_X_REQUEST_ID')
        if not request_id:
            import uuid
            request_id = str(uuid.uuid4())

        task = generate_tts_task.apply_async(
            args=[content, language, data.get('object_type', ''), data.get('object_id', None), force, request_id],
            queue=queue,
        )

        status_url = request.build_absolute_uri(f'/api/v1/articles/tts/status/{task.id}/')
        return Response({'task_id': task.id, 'status_url': status_url, 'queue': queue}, status=202)


class TTSStatusAPIView(GenericAPIView):
    """GET /api/v1/articles/tts/status/{task_id}/ — check TTS generation status."""
    permission_classes = [AllowAny]
    serializer_class = TTSStatusSerializer

    @extend_schema(auth=[], tags=['TTS'], responses={200: TTSStatusSerializer, 202: TTSStatusSerializer})
    def get(self, request, task_id: str):
        from celery.result import AsyncResult

        result = AsyncResult(task_id)
        state = result.state
        resp = {'task_id': task_id, 'state': state}
        if state == 'SUCCESS':
            data = result.result or {}
            resp.update({'tts_id': data.get('tts_id'), 'file_url': data.get('file_url')})
            return Response(resp)
        if state in ('PENDING', 'STARTED', 'RETRY'):
            return Response(resp, status=202)
        # FAILURE or other
        try:
            info = result.result
        except Exception:
            info = None
        resp['error'] = str(info) if info else 'failed'
        return Response(resp, status=500)


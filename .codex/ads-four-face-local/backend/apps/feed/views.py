from rest_framework.permissions import AllowAny
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from django.conf import settings
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema

from apps.feed.pagination import UnifiedFeedCursorPagination
from apps.feed.serializers import MostViewedFeedItemSerializer, TopStoryFeedItemSerializer, UnifiedFeedItemSerializer
from apps.feed.services.top_stories_service import TopStoriesService
from apps.feed.services.most_viewed_service import MostViewedContentService
from apps.feed.services.unified_feed_service import UnifiedFeedService
from apps.core.openapi import list_envelope_serializer
from apps.core.content_language import resolve_content_language


class UnifiedFeedView(APIView):
    permission_classes = [AllowAny]
    pagination_class = UnifiedFeedCursorPagination

    @extend_schema(
        auth=[],
        tags=['Unified Feed'],
        parameters=[
            OpenApiParameter('include', str, required=False, description='Feed content mix: all, articles, videos, ugc, etc.'),
            OpenApiParameter('lang', str, required=False, description='Language code.'),
            OpenApiParameter('language', str, required=False, description='Language code alias.'),
            OpenApiParameter('state', str, required=False),
            OpenApiParameter('district', str, required=False),
            OpenApiParameter('city', str, required=False),
            OpenApiParameter('village', str, required=False),
            OpenApiParameter('subdistrict', str, required=False),
            OpenApiParameter('scope', str, required=False, enum=['main', 'local'], description='main = broad ranked feed; local = strict location-filtered feed.'),
            OpenApiParameter('category', str, required=False),
            OpenApiParameter('cursor', str, required=False, description='Cursor token from meta.next/results.next.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page; maximum 50.'),
        ],
        responses={200: list_envelope_serializer('UnifiedFeedEnvelope', UnifiedFeedItemSerializer)},
    )
    def get(self, request):
        language = resolve_content_language(request)
        scope = request.query_params.get('scope', 'main')
        scope = scope if scope in {'main', 'local'} else 'main'
        service = UnifiedFeedService()
        items = service.get_feed(
            user=request.user,
            include=request.query_params.get('include', 'all'),
            language=language,
            state=request.query_params.get('state'),
            district=request.query_params.get('district') or request.query_params.get('city'),
            city=request.query_params.get('city'),
            village=request.query_params.get('village'),
            subdistrict=request.query_params.get('subdistrict'),
            category=request.query_params.get('category'),
            scope=scope,
        )
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(items, request, view=self)
        serializer = UnifiedFeedItemSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class HomeFeedView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Unified Feed'],
        parameters=[
            OpenApiParameter('lang', str, required=False, description='Language code.'),
            OpenApiParameter('language', str, required=False, description='Language code alias.'),
            OpenApiParameter('state', str, required=False),
            OpenApiParameter('district', str, required=False),
            OpenApiParameter('city', str, required=False),
            OpenApiParameter('village', str, required=False),
            OpenApiParameter('subdistrict', str, required=False),
            OpenApiParameter('mode', str, required=False, enum=['normal', 'lite'], description='lite returns smaller item payloads for slow/offline-first clients.'),
            OpenApiParameter('limit', int, required=False, description='Items per section; maximum 20.'),
        ],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Personalized home feed bootstrap with cache/offline hints.')},
    )
    def get(self, request):
        language = resolve_content_language(request)
        mode = request.query_params.get('mode', 'normal')
        lite = mode == 'lite'
        limit = self._limit(request)
        location = self._location(request)
        service = UnifiedFeedService()

        main_items = service.get_feed(
            user=request.user,
            include='all',
            language=language,
            category=request.query_params.get('category'),
            scope='main',
            limit_per_source=limit,
            **location,
        )
        local_items = []
        if any(location.values()):
            local_items = service.get_feed(
                user=request.user,
                include='all',
                language=language,
                category=request.query_params.get('category'),
                scope='local',
                limit_per_source=limit,
                **location,
            )

        cache_ttl = max(1, int(getattr(settings, 'HOME_FEED_CACHE_TTL_SECONDS', 60)))
        return Response({
            'generated_at': timezone.now().isoformat(),
            'language': language,
            'mode': 'lite' if lite else 'normal',
            'cache_ttl_seconds': cache_ttl,
            'location': location,
            'offline_support': {
                'cache_key_parts': ['language', 'state', 'district', 'subdistrict', 'village', 'mode'],
                'analytics_bulk_endpoint': '/api/v1/analytics/events/bulk/',
                'refresh_strategy': 'Use cached sections immediately, then refresh in background when network is available.',
            },
            'sections': [
                {
                    'key': 'personalized',
                    'title': 'For You',
                    'items': self._items(main_items[:limit], lite=lite),
                    'refresh_after_seconds': cache_ttl,
                },
                {
                    'key': 'local',
                    'title': 'Local',
                    'items': self._items(local_items[:limit], lite=lite),
                    'refresh_after_seconds': cache_ttl,
                },
            ],
        })

    @staticmethod
    def _location(request) -> dict:
        return {
            'state': request.query_params.get('state') or None,
            'district': request.query_params.get('district') or request.query_params.get('city') or None,
            'city': request.query_params.get('city') or None,
            'village': request.query_params.get('village') or None,
            'subdistrict': request.query_params.get('subdistrict') or None,
        }

    @staticmethod
    def _limit(request) -> int:
        try:
            value = int(request.query_params.get('limit') or 10)
        except (TypeError, ValueError):
            value = 10
        return max(1, min(value, 20))

    @staticmethod
    def _items(items: list[dict], *, lite: bool) -> list[dict]:
        serialized = UnifiedFeedItemSerializer(items, many=True).data
        if not lite:
            return serialized
        lite_items = []
        for item in serialized:
            lite_items.append({
                'id': item['id'],
                'type': item['type'],
                'title': item['title'],
                'summary': item.get('summary', '')[:160],
                'thumbnail_url': item.get('thumbnail_url', ''),
                'created_at': item.get('created_at'),
                'district': item.get('district', ''),
                'state': item.get('state', ''),
                'priority_score': item.get('priority_score', 0),
                'metadata': {
                    'slug': item.get('metadata', {}).get('slug', ''),
                    'share_url': item.get('metadata', {}).get('share_url', ''),
                    'language': item.get('metadata', {}).get('language', ''),
                },
            })
        return lite_items


class TopStoriesView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[], tags=['Unified Feed'],
        description='Published articles and approved UGC: active editorial highlights first, then recent popular news.',
        parameters=[
            OpenApiParameter('lang', str, required=False),
            OpenApiParameter('limit', int, required=False, description='Default 10; range 1-20.'),
            *[OpenApiParameter(field, str, required=False)
              for field in ('state', 'district', 'city', 'subdistrict', 'village')],
        ],
        responses={200: list_envelope_serializer('TopStoriesEnvelope', TopStoryFeedItemSerializer)},
    )
    def get(self, request):
        try:
            limit = int(request.query_params.get('limit') or 10)
        except (TypeError, ValueError):
            raise ValidationError({'limit': 'limit must be an integer between 1 and 20.'})
        if not 1 <= limit <= 20:
            raise ValidationError({'limit': 'limit must be between 1 and 20.'})
        location = {field: request.query_params.get(field)
                    for field in ('state', 'district', 'city', 'subdistrict', 'village')}
        items = TopStoriesService().get_items(
            user=request.user if request.user.is_authenticated else None,
            language=resolve_content_language(request), limit=limit, location=location,
        )
        return Response(TopStoryFeedItemSerializer(items, many=True).data)


class MostViewedContentView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Unified Feed'],
        description=(
            'Published Articles and approved Citizen News ranked together by unique readers '
            'during the requested period. Items use the unified feed shape and identify their '
            'source with `type` (`article` or `ugc`).'
        ),
        parameters=[
            OpenApiParameter('lang', str, required=False, enum=['te', 'en', 'hi', 'ta', 'all']),
            OpenApiParameter('period', str, required=False, enum=['24h', '7d']),
            OpenApiParameter('limit', int, required=False, description='Default 10; maximum 20.'),
            OpenApiParameter('state', str, required=False),
            OpenApiParameter('district', str, required=False),
            OpenApiParameter('city', str, required=False),
            OpenApiParameter('subdistrict', str, required=False),
            OpenApiParameter('village', str, required=False),
        ],
        responses={200: list_envelope_serializer('MostViewedContentEnvelope', MostViewedFeedItemSerializer)},
    )
    def get(self, request):
        period = (request.query_params.get('period') or '24h').strip().lower()
        if period not in MostViewedContentService.PERIODS:
            raise ValidationError({'period': 'period must be one of: 24h, 7d.'})
        try:
            limit = int(request.query_params.get('limit') or 10)
        except (TypeError, ValueError):
            raise ValidationError({'limit': 'limit must be an integer between 1 and 20.'})
        if not 1 <= limit <= 20:
            raise ValidationError({'limit': 'limit must be between 1 and 20.'})

        location = {
            'state': request.query_params.get('state'),
            'district': request.query_params.get('district') or request.query_params.get('city'),
            'city': request.query_params.get('city'),
            'subdistrict': request.query_params.get('subdistrict'),
            'village': request.query_params.get('village'),
        }
        items = MostViewedContentService().get_items(
            user=request.user if request.user.is_authenticated else None,
            language=resolve_content_language(request),
            period=period,
            limit=limit,
            location=location,
        )
        return Response(MostViewedFeedItemSerializer(items, many=True).data)

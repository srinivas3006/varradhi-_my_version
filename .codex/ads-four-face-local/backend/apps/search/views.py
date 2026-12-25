"""
Search views.

SearchView       — Public article search with pg_trgm + tsvector
TrendingView     — Admin: trending keywords
ZeroResultView   — Admin: zero-result queries (content gap analysis)
"""
import logging
import math
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import ValidationError
from rest_framework.throttling import ScopedRateThrottle
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from drf_spectacular.types import OpenApiTypes

from apps.core.openapi import object_envelope_serializer
from apps.analytics.serializers import TrendRowSerializer
from apps.articles.serializers import (
    ArticleFeedSerializer,
    BlogSerializer,
    EPaperSerializer,
    LiveNewsSerializer,
    NewsVideoSerializer,
)
from apps.categories.serializers import CategorySerializer
from apps.polls.serializers import PollSerializer
from apps.posters.serializers import PosterSerializer
from apps.quotes.serializers import RandomQuoteSerializer
from apps.ugc.serializers import UGCFeedItemSerializer
from .services import SearchService
from .serializers import SearchResultSerializer, TrendingKeywordSerializer

logger = logging.getLogger(__name__)


class SearchView(APIView):
    """
    GET /api/v1/search/?q=ipl&lang=en&category=sports

    Query params:
      q         — required, search keyword
      lang      — optional, language filter (default: en)
      category  — optional, category slug filter
    """
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'search'

    @extend_schema(
        auth=[],
        tags=['Search'],
        parameters=[
            OpenApiParameter(name='q', type=str, location=OpenApiParameter.QUERY, required=True),
            OpenApiParameter(name='lang', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='category', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='state', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='district', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='city', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='subdistrict', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='village', type=str, location=OpenApiParameter.QUERY, required=False),
        ],
        responses={200: object_envelope_serializer('SearchResultEnvelope', SearchResultSerializer)},
    )
    def get(self, request):
        keyword = request.query_params.get('q', '').strip()
        if not keyword:
            raise ValidationError({'q': 'Search keyword is required.'})

        if len(keyword) < 2:
            raise ValidationError({'q': 'Search keyword must be at least 2 characters.'})

        language = request.query_params.get('lang')
        if not language and request.user.is_authenticated:
            language = getattr(request.user, 'preferred_language', None)
        language = language or 'all'
        category_slug = request.query_params.get('category', None)
        try:
            page = max(1, int(request.query_params.get('page', 1)))
            page_size = max(1, min(int(request.query_params.get('page_size', 20)), 100))
        except (TypeError, ValueError):
            raise ValidationError({'page': 'page and page_size must be positive integers.'})
        user = request.user if request.user.is_authenticated else None
        location = {
            key: (request.query_params.get(key) or '').strip()
            for key in ('state', 'district', 'city', 'subdistrict', 'village')
        }

        results_qs, result_count = SearchService.search_articles(
            keyword=keyword,
            language=language,
            user=user,
            category_slug=category_slug,
            log_search=False,
            location=location,
            page=page,
            page_size=page_size,
        )

        article_results = list(results_qs)
        serializer = ArticleFeedSerializer(
            article_results,
            many=True,
            context={'request': request},
        )

        from apps.polls.targeting import request_location
        from rest_framework.exceptions import PermissionDenied
        try:
            poll_location = request_location(request)
        except PermissionDenied:
            # Invalid poll credentials must not break unrelated article search.
            poll_location = (None, None)
        universal = SearchService.search_universal(
            keyword,
            language=language,
            user=user,
            category_slug=category_slug,
            location=location,
            matched_article_ids=[article.id for article in article_results],
            poll_location=poll_location,
        )
        serializer_context = {'request': request}
        sections = {
            'articles': serializer.data,
            'ugc': UGCFeedItemSerializer(universal['ugc'], many=True, context=serializer_context).data,
            'posters': PosterSerializer(universal['posters'], many=True, context=serializer_context).data,
            'polls': PollSerializer(universal['polls'], many=True, context=serializer_context).data,
            'quotes': RandomQuoteSerializer(universal['quotes'], many=True).data,
            'categories': CategorySerializer(universal['categories'], many=True, context=serializer_context).data,
            'blogs': BlogSerializer(universal['blogs'], many=True, context=serializer_context).data,
            'epapers': EPaperSerializer(universal['epapers'], many=True, context=serializer_context).data,
            'live_news': LiveNewsSerializer(universal['live_news'], many=True, context=serializer_context).data,
            'videos': NewsVideoSerializer(universal['videos'], many=True, context=serializer_context).data,
            'trends': TrendRowSerializer(universal['trends'], many=True).data,
            'recommendations': ArticleFeedSerializer(
                universal['recommendations'], many=True, context=serializer_context
            ).data,
        }
        counts = {name: len(items) for name, items in sections.items()}
        universal_result_count = sum(
            count for name, count in counts.items() if name != 'recommendations'
        )
        SearchService._log_search_async(
            keyword=keyword,
            result_count=universal_result_count,
            language=language,
            user_id=user.id if user else None,
        )

        response = Response({
            'keyword': keyword,
            'result_count': result_count,
            'suggestions': SearchService.get_suggestions(keyword, language=language) if universal_result_count == 0 else [],
            'filters': {
                'language': language,
                'category': category_slug or '',
            },
            'cache_ttl_seconds': SearchService.cache_ttl(),
            'pagination': {
                'page': page,
                'page_size': page_size,
                'total_results': result_count,
                'total_pages': math.ceil(result_count / page_size) if result_count else 0,
                'has_next': page * page_size < result_count,
                'has_previous': page > 1,
            },
            'results': serializer.data,
            'universal_result_count': universal_result_count,
            'counts': counts,
            'sections': sections,
        })
        response['Cache-Control'] = 'private, no-store'
        return response


class TrendingSearchView(APIView):
    """
    GET /api/v1/search/trending/?days=7
    Admin: most searched keywords.
    """
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Search'],
        parameters=[OpenApiParameter(name='days', type=int, location=OpenApiParameter.QUERY, required=False)],
        responses={200: TrendingKeywordSerializer(many=True)},
    )
    def get(self, request):
        from apps.core.query_params import query_int
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        trending = SearchService.get_trending_keywords(days=days)
        serializer = TrendingKeywordSerializer(trending, many=True)
        return Response(serializer.data)


class ZeroResultSearchView(APIView):
    """
    GET /api/v1/search/zero-results/?days=7
    Admin: keywords that returned no results (content gap analysis).
    """
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Search'],
        parameters=[OpenApiParameter(name='days', type=int, location=OpenApiParameter.QUERY, required=False)],
        responses={200: TrendingKeywordSerializer(many=True)},
    )
    def get(self, request):
        from apps.core.query_params import query_int
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        gaps = SearchService.get_zero_result_keywords(days=days)
        serializer = TrendingKeywordSerializer(gaps, many=True)
        return Response(serializer.data)

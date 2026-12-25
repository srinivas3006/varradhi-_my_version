from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema

from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser
from apps.core.query_params import query_int
from apps.search.models import SearchLog
from apps.search.serializers import SearchLogAdminSerializer, TrendingKeywordSerializer
from apps.search.services import SearchService
from apps.search.tasks import anonymize_old_search_logs


class SearchLogAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Search'],
        parameters=[
            OpenApiParameter('keyword', str, required=False),
            OpenApiParameter('zero_results', bool, required=False),
            OpenApiParameter('is_anonymized', bool, required=False),
        ],
        responses={200: SearchLogAdminSerializer(many=True)},
    )
    def get(self, request):
        queryset = SearchLog.objects.select_related('user').all().order_by('-created_at', '-id')
        keyword = request.query_params.get('keyword')
        zero_results = request.query_params.get('zero_results')
        anonymized = request.query_params.get('is_anonymized')

        if keyword:
            queryset = queryset.filter(keyword__icontains=keyword)
        if zero_results == 'true':
            queryset = queryset.filter(result_count=0)
        elif zero_results == 'false':
            queryset = queryset.filter(result_count__gt=0)
        if anonymized in {'true', 'false'}:
            queryset = queryset.filter(is_anonymized=(anonymized == 'true'))

        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = SearchLogAdminSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class SearchAdminTrendingView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Search'],
        parameters=[
            OpenApiParameter('days', OpenApiTypes.INT, required=False),
            OpenApiParameter('limit', OpenApiTypes.INT, required=False),
        ],
        responses={200: TrendingKeywordSerializer(many=True)},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        limit = query_int(request, 'limit', 20, min_value=1, max_value=100)
        serializer = TrendingKeywordSerializer(SearchService.get_trending_keywords(days=days, limit=limit), many=True)
        return Response(serializer.data)


class SearchAdminZeroResultsView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Search'],
        parameters=[
            OpenApiParameter('days', OpenApiTypes.INT, required=False),
            OpenApiParameter('limit', OpenApiTypes.INT, required=False),
        ],
        responses={200: TrendingKeywordSerializer(many=True)},
    )
    def get(self, request):
        days = query_int(request, 'days', 7, min_value=1, max_value=90)
        limit = query_int(request, 'limit', 20, min_value=1, max_value=100)
        serializer = TrendingKeywordSerializer(SearchService.get_zero_result_keywords(days=days, limit=limit), many=True)
        return Response(serializer.data)


class SearchLogAnonymizeAdminView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Search'],
        request=None,
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Search anonymization job result.')},
    )
    def post(self, request):
        updated = anonymize_old_search_logs()
        return Response({'status': 'ok', 'updated': int(updated or 0)})

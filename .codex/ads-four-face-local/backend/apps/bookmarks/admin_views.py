from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.bookmarks.models import Bookmark
from apps.bookmarks.serializers import BookmarkAdminSerializer
from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser


class BookmarkAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_bookmarks_list',
        tags=['Admin Bookmarks'],
        parameters=[
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('article', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: list_envelope_serializer('AdminBookmarkListEnvelope', BookmarkAdminSerializer)},
    )
    def get(self, request):
        queryset = self._base_queryset()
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
        return paginator.get_paginated_response(BookmarkAdminSerializer(page, many=True).data)

    @staticmethod
    def _base_queryset():
        return Bookmark.objects.select_related('user', 'article').order_by('-created_at', '-id')


class BookmarkAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_bookmarks_retrieve',
        tags=['Admin Bookmarks'],
        responses={200: object_envelope_serializer('AdminBookmarkDetailEnvelope', BookmarkAdminSerializer)},
    )
    def get(self, request, bookmark_id):
        bookmark = get_object_or_404(BookmarkAdminListView._base_queryset(), id=bookmark_id)
        return Response(BookmarkAdminSerializer(bookmark).data)

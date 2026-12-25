"""
Categories are read-heavy with almost no writes.
Cache the list aggressively and invalidate only on admin mutations.
"""
import logging

from django.db import IntegrityError
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsContentReferenceReader
from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from .cache import invalidate_category_cache
from .models import Category
from .serializers import CategoryAdminRequestSerializer, CategoryAdminSerializer, CategorySerializer

logger = logging.getLogger(__name__)

CATEGORY_CACHE_TTL = 60 * 60


class CategoryListView(APIView):
    """GET /api/v1/categories/"""

    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Categories'],
        responses={200: list_envelope_serializer('CategoryListEnvelope', CategorySerializer)},
        examples=[
            OpenApiExample(
                'Category List Response',
                value=[{
                    'id': '2d35a2f8-0e71-45c0-a2d1-fec74ec1b7ff',
                    'name': 'Sports',
                    'slug': 'sports',
                    'display_name': 'Sports',
                    'icon_url': 'https://cdn.example.com/icons/sports.png',
                    'color_hex': '#1A237E',
                    'sort_order': 1,
                }],
                response_only=True,
            ),
        ],
    )
    @method_decorator(cache_page(CATEGORY_CACHE_TTL))
    def get(self, request):
        categories = (
            Category.objects.filter(is_active=True).only(
                'id', 'name', 'slug', 'name_translations', 'icon_url', 'color_hex', 'sort_order'
            )
        )
        serializer = CategorySerializer(categories, many=True, context={'request': request})
        return Response(serializer.data)


class CategoryAdminListCreateView(APIView):
    """Admin category list/create."""

    permission_classes = [IsContentReferenceReader]

    @extend_schema(
        operation_id='admin_api_categories_list',
        tags=['Categories Admin'],
        responses={200: list_envelope_serializer('CategoryAdminListEnvelope', CategoryAdminSerializer)},
    )
    def get(self, request):
        categories = Category.all_objects.filter(deleted_at__isnull=True).order_by('sort_order', 'name')
        serializer = CategoryAdminSerializer(categories, many=True, context={'request': request})
        return Response(serializer.data)

    @extend_schema(
        tags=['Categories Admin'],
        request=CategoryAdminRequestSerializer,
        responses={201: object_envelope_serializer('CategoryCreateEnvelope', CategorySerializer)},
        examples=[
            OpenApiExample(
                'Admin category create',
                value={
                    'name': 'Local News',
                    'slug': 'local-news',
                    'name_translations': {
                        'te': 'స్థానిక వార్తలు',
                        'hi': 'स्थानीय समाचार',
                    },
                    'description': 'District and village-level local news updates.',
                    'icon_url': 'https://cdn.varadhi.example.com/icons/local-news.png',
                    'color_hex': '#1A237E',
                    'sort_order': 1,
                    'is_active': True,
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = CategoryAdminRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            category = serializer.save()
        except IntegrityError:
            raise serializers.ValidationError({'detail': 'A category with this name or slug already exists.'})
        self._invalidate_category_cache()
        return Response(
            CategorySerializer(category, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    def _invalidate_category_cache(self):
        invalidate_category_cache()


class CategoryAdminDetailView(APIView):
    """Admin category detail/update/delete."""

    permission_classes = [IsContentReferenceReader]

    @extend_schema(
        operation_id='admin_api_categories_retrieve',
        tags=['Categories Admin'],
        responses={200: object_envelope_serializer('CategoryAdminDetailEnvelope', CategoryAdminSerializer)},
    )
    def get(self, request, slug):
        category = self._get_or_404(slug)
        return Response(CategoryAdminSerializer(category, context={'request': request}).data)

    @extend_schema(
        tags=['Categories Admin'],
        request=CategoryAdminRequestSerializer,
        responses={200: object_envelope_serializer('CategoryUpdateEnvelope', CategorySerializer)},
    )
    def patch(self, request, slug):
        category = self._get_or_404(slug)
        serializer = CategoryAdminRequestSerializer(category, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
        except IntegrityError:
            raise serializers.ValidationError({'detail': 'A category with this name or slug already exists.'})
        self._invalidate_category_cache()
        return Response(CategorySerializer(category, context={'request': request}).data)

    @extend_schema(
        tags=['Categories Admin'],
        responses={204: OpenApiResponse(description='Category deleted.')},
    )
    def delete(self, request, slug):
        category = self._get_or_404(slug)
        category.delete()
        self._invalidate_category_cache()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _get_or_404(self, slug):
        try:
            return Category.objects.get(slug=slug)
        except Category.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound(f'Category "{slug}" not found.')

    def _invalidate_category_cache(self):
        invalidate_category_cache()

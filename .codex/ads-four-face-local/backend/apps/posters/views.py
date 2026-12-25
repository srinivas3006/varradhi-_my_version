from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from django.db import transaction
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsAdminUser
from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.core.pagination import CursorPagination
from apps.posters.models import Poster, PosterCategory, PosterImage, poster_public_visibility_q
from apps.posters.serializers import (
    PosterAdminSerializer,
    PosterCategorySerializer,
    PosterImageAdminSerializer,
    PosterSerializer,
)


class PosterCategoryListView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(auth=[], tags=['Posters'], responses={200: PosterCategorySerializer(many=True)})
    def get(self, request):
        categories = PosterCategory.objects.filter(is_active=True).order_by('sort_order', 'name', 'id')
        return Response(PosterCategorySerializer(categories, many=True).data)


class PosterCategoryAdminListCreateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Posters Admin'], responses={200: PosterCategorySerializer(many=True)})
    def get(self, request):
        categories = PosterCategory.objects.all().order_by('sort_order', 'name', 'id')
        return Response(PosterCategorySerializer(categories, many=True).data)

    @extend_schema(tags=['Posters Admin'], request=PosterCategorySerializer, responses={201: PosterCategorySerializer})
    def post(self, request):
        serializer = PosterCategorySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        category = serializer.save()
        return Response(PosterCategorySerializer(category).data, status=status.HTTP_201_CREATED)


class PosterCategoryAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @staticmethod
    def _get_or_404(category_id):
        from django.shortcuts import get_object_or_404

        return get_object_or_404(PosterCategory, id=category_id)

    @extend_schema(tags=['Posters Admin'], responses={200: PosterCategorySerializer})
    def get(self, request, category_id):
        return Response(PosterCategorySerializer(self._get_or_404(category_id)).data)

    @extend_schema(tags=['Posters Admin'], request=PosterCategorySerializer, responses={200: PosterCategorySerializer})
    @transaction.atomic
    def patch(self, request, category_id):
        category = self._get_or_404(category_id)
        old_slug = category.slug
        serializer = PosterCategorySerializer(category, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        category = serializer.save()
        if category.slug != old_slug:
            Poster.objects.filter(category=old_slug).update(category=category.slug)
        return Response(PosterCategorySerializer(category).data)

    @extend_schema(tags=['Posters Admin'], responses={204: OpenApiResponse(description='Poster category deleted.')})
    def delete(self, request, category_id):
        category = self._get_or_404(category_id)
        if Poster.objects.filter(category=category.slug).exists():
            return Response(
                {'detail': 'Category is used by posters. Deactivate it or move those posters first.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        category.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PosterListView(APIView):
    permission_classes = [AllowAny]
    pagination_class = CursorPagination

    @extend_schema(
        auth=[],
        tags=['Posters'],
        description=(
            'Public poster/card feed for APK home sections such as good morning, devotional, '
            'festival, daily quote, jyothishyam, panchangam, health tip, education, and government update cards. '
            'Only active posters are returned. The response is wrapped by the standard VARADHI envelope.'
        ),
        parameters=[
            OpenApiParameter(
                'category',
                str,
                required=False,
                description='Filter cards by poster category.',
            ),
            OpenApiParameter('lang', str, required=False, description='Language code such as te or en; all disables filtering.'),
            OpenApiParameter('cursor', str, required=False, description='Cursor token from meta.next for the next page.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page; maximum 100.'),
        ],
        responses={200: list_envelope_serializer('PosterListEnvelope', PosterSerializer)},
        examples=[
            OpenApiExample(
                'Public poster feed response',
                value={
                    'data': [
                        {
                            'id': '7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39',
                            'title': 'Good Morning',
                            'category': 'good_morning',
                            'image_url': 'https://cdn.varadhi.example.com/posters/good-morning.jpg',
                            'thumbnail_url': '',
                            'images': [
                                {
                                    'id': '7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39',
                                    'image_url': 'https://cdn.varadhi.example.com/posters/good-morning.jpg',
                                    'caption': '',
                                    'sort_order': 0,
                                }
                            ],
                            'language': 'te',
                            'festival_name': '',
                            'event_date': None,
                            'share_url': 'https://vaaradhinews.com/poster/7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39/',
                            'created_at': '2026-06-21T08:00:00+05:30',
                        }
                    ],
                    'meta': {'count': 20, 'next': None, 'previous': None},
                    'errors': None,
                },
                response_only=True,
            )
        ],
    )
    def get(self, request):
        queryset = Poster.objects.filter(poster_public_visibility_q()).prefetch_related('images')
        category = request.query_params.get('category')
        language = request.query_params.get('lang')
        if category:
            queryset = queryset.filter(category=category)
        if language and language.strip().lower() != 'all':
            queryset = queryset.filter(language=language)
        queryset = queryset.order_by('sort_order', '-event_date', '-created_at', '-id')

        paginator = self.pagination_class()
        paginator.ordering = ('sort_order', '-event_date', '-created_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = PosterSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


class PosterDetailView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(auth=[], tags=['Posters'], responses={200: object_envelope_serializer('PosterDetailEnvelope', PosterSerializer), 404: OpenApiResponse(description='Not found.')})
    def get(self, request, poster_id):
        from django.shortcuts import get_object_or_404
        from rest_framework.exceptions import NotFound
        from apps.notifications.publication import PublicationNotificationService
        poster = get_object_or_404(
            Poster.objects.filter(poster_public_visibility_q()).prefetch_related('images'),
            pk=poster_id,
        )
        if not PublicationNotificationService.visible('poster', poster):
            raise NotFound()
        return Response(PosterSerializer(poster, context={'request': request}).data)


class PosterAdminListCreateView(APIView):
    permission_classes = [IsAdminUser]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id='api_v1_posters_admin_list',
        tags=['Posters Admin'],
        description='Admin-only poster/card list. Requires JWT staff/admin access. Supports cursor pagination and category filtering.',
        parameters=[
            OpenApiParameter(
                'category',
                str,
                required=False,
                description='Filter admin poster list by category.',
            ),
            OpenApiParameter('cursor', str, required=False, description='Cursor token from meta.next for the next page.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page; maximum 100.'),
        ],
        responses={200: list_envelope_serializer('PosterAdminListEnvelope', PosterAdminSerializer)},
        examples=[
            OpenApiExample(
                'Admin poster list response',
                value={
                    'data': [
                        {
                            'id': '7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39',
                            'title': 'Daily Quote',
                            'category': 'daily_quote',
                            'image': None,
                            'image_url': 'https://cdn.varadhi.example.com/posters/daily-quote.jpg',
                            'image_url_resolved': 'https://cdn.varadhi.example.com/posters/daily-quote.jpg',
                            'thumbnail_url': '',
                            'images': [
                                {
                                    'id': '1e709f35-f4cd-4d6a-9ca0-4eb69786c6df',
                                    'image_url': 'https://cdn.varadhi.example.com/posters/daily-quote-2.jpg',
                                    'caption': 'Second card',
                                    'sort_order': 1,
                                }
                            ],
                            'language': 'te',
                            'festival_name': '',
                            'event_date': None,
                            'is_active': True,
                            'sort_order': 1,
                            'created_at': '2026-06-21T08:00:00+05:30',
                            'updated_at': '2026-06-21T08:00:00+05:30',
                        }
                    ],
                    'meta': {'count': 20, 'next': None, 'previous': None},
                    'errors': None,
                },
                response_only=True,
            )
        ],
    )
    def get(self, request):
        queryset = Poster.objects.prefetch_related('images').all().order_by('sort_order', '-created_at', '-id')
        category = request.query_params.get('category')
        if category:
            queryset = queryset.filter(category=category)
        paginator = self.pagination_class()
        paginator.ordering = ('sort_order', '-created_at', '-id')
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(PosterAdminSerializer(page, many=True, context={'request': request}).data)

    @extend_schema(
        operation_id='api_v1_posters_admin_create',
        tags=['Posters Admin'],
        description=(
            'Admin-only poster/card create endpoint. Requires either uploaded image file or image_url. '
            'Use multipart/form-data for direct upload, or JSON when using an existing CDN/S3 URL.'
        ),
        request=PosterAdminSerializer,
        responses={201: object_envelope_serializer('PosterAdminCreateEnvelope', PosterAdminSerializer)},
        examples=[
            OpenApiExample(
                'Create poster using image_url',
                value={
                    'title': 'Daily Quote',
                    'category': 'daily_quote',
                    'image_url': 'https://cdn.varadhi.example.com/posters/daily-quote.jpg',
                    'thumbnail_url': '',
                    'language': 'te',
                    'festival_name': '',
                    'event_date': None,
                    'is_active': True,
                    'sort_order': 1,
                },
                request_only=True,
            ),
            OpenApiExample(
                'Create poster using file upload',
                value={
                    'title': 'Good Morning',
                    'category': 'good_morning',
                    'image': '<binary file>',
                    'thumbnail_url': '',
                    'language': 'te',
                    'festival_name': '',
                    'event_date': None,
                    'is_active': True,
                    'sort_order': 1,
                },
                request_only=True,
            ),
            OpenApiExample(
                'Admin poster create response',
                value={
                    'data': {
                        'id': '7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39',
                        'title': 'Daily Quote',
                        'category': 'daily_quote',
                        'image': None,
                        'image_url': 'https://cdn.varadhi.example.com/posters/daily-quote.jpg',
                        'image_url_resolved': 'https://cdn.varadhi.example.com/posters/daily-quote.jpg',
                        'thumbnail_url': '',
                        'images': [],
                        'language': 'te',
                        'festival_name': '',
                        'event_date': None,
                        'is_active': True,
                        'sort_order': 1,
                        'created_at': '2026-06-21T08:00:00+05:30',
                        'updated_at': '2026-06-21T08:00:00+05:30',
                    },
                    'meta': {},
                    'errors': None,
                },
                response_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = PosterAdminSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        poster = serializer.save()
        return Response(PosterAdminSerializer(poster, context={'request': request}).data, status=status.HTTP_201_CREATED)


class PosterAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_posters_admin_detail_retrieve',
        tags=['Posters Admin'],
        description='Admin-only poster detail by poster UUID. Returns the standard VARADHI envelope.',
        responses={200: object_envelope_serializer('PosterAdminDetailEnvelope', PosterAdminSerializer)},
    )
    def get(self, request, poster_id):
        poster = self._get_or_404(poster_id)
        return Response(PosterAdminSerializer(poster, context={'request': request}).data)

    @extend_schema(
        operation_id='api_v1_posters_admin_detail_patch',
        tags=['Posters Admin'],
        description='Admin-only partial update. Can update title, category, image/image_url, language, date, active status, and sort order.',
        request=PosterAdminSerializer,
        responses={200: object_envelope_serializer('PosterAdminUpdateEnvelope', PosterAdminSerializer)},
        examples=[
            OpenApiExample(
                'Update poster status and order',
                value={'is_active': True, 'sort_order': 2},
                request_only=True,
            )
        ],
    )
    def patch(self, request, poster_id):
        poster = self._get_or_404(poster_id)
        serializer = PosterAdminSerializer(poster, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        poster = serializer.save()
        return Response(PosterAdminSerializer(poster, context={'request': request}).data)

    @extend_schema(
        operation_id='api_v1_posters_admin_detail_delete',
        tags=['Posters Admin'],
        description='Admin-only soft delete. This sets is_active=false so the poster disappears from the public feed.',
        responses={204: OpenApiResponse(description='Poster deactivated.')},
    )
    def delete(self, request, poster_id):
        poster = self._get_or_404(poster_id)
        poster.is_active = False
        poster.save(update_fields=['is_active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)

    @staticmethod
    def _get_or_404(poster_id):
        try:
            return Poster.objects.prefetch_related('images').get(id=poster_id)
        except Poster.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Poster not found.')


class PosterImageAdminCreateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_posters_admin_image_create',
        tags=['Posters Admin'],
        description=(
            'Admin-only endpoint to add extra images/cards under a poster. Frontend can render the public images array '
            'as a swipe carousel. Requires either uploaded image file or image_url.'
        ),
        request=PosterImageAdminSerializer,
        responses={201: object_envelope_serializer('PosterImageAdminCreateEnvelope', PosterImageAdminSerializer)},
        examples=[
            OpenApiExample(
                'Add poster image using URL or upload',
                value={
                    'image': '<optional binary file>',
                    'image_url': 'https://cdn.varadhi.example.com/posters/daily-quote-2.jpg',
                    'caption': 'Daily quote card',
                    'sort_order': 1,
                    'is_active': True,
                },
                request_only=True,
            ),
            OpenApiExample(
                'Poster image create response',
                value={
                    'data': {
                        'id': '1e709f35-f4cd-4d6a-9ca0-4eb69786c6df',
                        'poster': '7f31e7ef-7a4f-40f1-bb61-a7b7fcb02d39',
                        'image': None,
                        'image_url': 'https://cdn.varadhi.example.com/posters/daily-quote-2.jpg',
                        'image_url_resolved': 'https://cdn.varadhi.example.com/posters/daily-quote-2.jpg',
                        'caption': 'Daily quote card',
                        'sort_order': 1,
                        'is_active': True,
                        'created_at': '2026-06-21T08:00:00+05:30',
                        'updated_at': '2026-06-21T08:00:00+05:30',
                    },
                    'meta': {},
                    'errors': None,
                },
                response_only=True,
            ),
        ],
    )
    def post(self, request, poster_id):
        try:
            poster = Poster.objects.get(id=poster_id)
        except Poster.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Poster not found.')
        serializer = PosterImageAdminSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        image = serializer.save(poster=poster)
        return Response(PosterImageAdminSerializer(image, context={'request': request}).data, status=status.HTTP_201_CREATED)


class PosterImageAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='api_v1_posters_admin_image_patch',
        tags=['Posters Admin'],
        description='Admin-only partial update for a poster child image. Use this for caption, sort order, active status, or image replacement.',
        request=PosterImageAdminSerializer,
        responses={200: object_envelope_serializer('PosterImageAdminUpdateEnvelope', PosterImageAdminSerializer)},
        examples=[
            OpenApiExample(
                'Reorder poster image',
                value={'caption': 'Updated card caption', 'sort_order': 2, 'is_active': True},
                request_only=True,
            )
        ],
    )
    def patch(self, request, poster_id, image_id):
        image = self._get_or_404(poster_id, image_id)
        serializer = PosterImageAdminSerializer(image, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        image = serializer.save()
        return Response(PosterImageAdminSerializer(image, context={'request': request}).data)

    @extend_schema(
        operation_id='api_v1_posters_admin_image_delete',
        tags=['Posters Admin'],
        description='Admin-only soft delete for a poster child image. This sets is_active=false.',
        responses={204: OpenApiResponse(description='Poster image deactivated.')},
    )
    def delete(self, request, poster_id, image_id):
        image = self._get_or_404(poster_id, image_id)
        image.is_active = False
        image.save(update_fields=['is_active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)

    @staticmethod
    def _get_or_404(poster_id, image_id):
        try:
            return PosterImage.objects.get(id=image_id, poster_id=poster_id)
        except PosterImage.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Poster image not found.')

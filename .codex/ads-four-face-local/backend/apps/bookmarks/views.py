"""
Bookmarks — simple toggle pattern.
POST to /bookmarks/ with article_id → adds bookmark.
DELETE to /bookmarks/{id}/ → removes it.
"""
import logging

from django.db.models import Prefetch
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers

from apps.core.openapi import envelope_serializer, list_envelope_serializer
from apps.articles.models import ArticleMedia
from apps.articles.services.reaction_service import ArticleReactionService
from apps.ugc.models import UGCBookmark, UGCUserProfile, UserNewsSubmissionMedia
from apps.ugc.services.engagement_service import attach_ugc_engagement
from .models import Bookmark
from .pagination import BookmarkCursor, decode_cursor, encode_cursor, item_key, key_filter
from .serializers import CombinedBookmarkSerializer, BookmarkCreateSerializer

logger = logging.getLogger(__name__)


class BookmarkListCreateView(APIView):
    """
    GET  /api/v1/bookmarks/  — Paginated list of user's bookmarks
    POST /api/v1/bookmarks/  — Add a bookmark
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=['Bookmarks'], responses={200: list_envelope_serializer('BookmarkListEnvelope', CombinedBookmarkSerializer)})
    def get(self, request):
        try:
            page_size = min(max(int(request.query_params.get('page_size', 20)), 1), 100)
        except (TypeError, ValueError):
            raise ValidationError({'page_size': 'A valid integer is required.'})
        cursor = decode_cursor(request.query_params.get('cursor'))

        article_bookmarks = (
            Bookmark.objects
            .filter(user=request.user)
            .select_related(
                'article',
                'article__category',
                'article__author',
            )
            .prefetch_related(Prefetch('article__media_items', queryset=ArticleMedia.objects.order_by('sort_order', 'created_at', 'id')))
        )
        blocked_users = UGCUserProfile.objects.filter(is_blocked_uploader=True).values('user_id')
        ugc_bookmarks = (
            UGCBookmark.objects
            .filter(
                user=request.user,
                submission__status='APPROVED',
            )
            .exclude(submission__user_id__in=blocked_users)
            .select_related(
                'submission',
                'submission__user',
                'submission__user__ugc_profile',
                'submission__canonical_state',
                'submission__canonical_district__state',
                'submission__canonical_subdistrict__district__state',
                'submission__canonical_village__subdistrict__district__state',
            )
            .prefetch_related(Prefetch('submission__media_items', queryset=UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')))
        )

        reverse = bool(cursor and cursor.reverse)
        if cursor:
            article_bookmarks = article_bookmarks.filter(key_filter('article', cursor, after=reverse))
            ugc_bookmarks = ugc_bookmarks.filter(key_filter('ugc', cursor, after=reverse))
        ordering = ('created_at', 'id') if reverse else ('-created_at', '-id')
        article_rows = list(article_bookmarks.order_by(*ordering)[:page_size + 1])
        ugc_rows = list(ugc_bookmarks.order_by(*ordering)[:page_size + 1])

        for bookmark in article_rows:
            bookmark.article.is_bookmarked = True
        submissions = [bookmark.submission for bookmark in ugc_rows]
        if submissions:
            attach_ugc_engagement(
                submissions,
                actor=ArticleReactionService.actor_from_request(request),
                user=request.user,
            )

        items = [
            {
                'id': bookmark.id,
                'feed_item_type': 'article',
                'content_id': bookmark.article_id,
                'article': bookmark.article,
                'ugc': None,
                'created_at': bookmark.created_at,
            }
            for bookmark in article_rows
        ] + [
            {
                'id': bookmark.id,
                'feed_item_type': 'ugc',
                'content_id': bookmark.submission_id,
                'article': None,
                'ugc': bookmark.submission,
                'created_at': bookmark.created_at,
            }
            for bookmark in ugc_rows
        ]
        items.sort(key=item_key, reverse=not reverse)
        items = items[:page_size]
        if reverse:
            items.reverse()

        next_url = self._cursor_url(request, items[-1], reverse=False) if items and self._has_items_after(
            article_bookmarks=Bookmark.objects.filter(user=request.user),
            ugc_bookmarks=UGCBookmark.objects.filter(
                user=request.user,
                submission__status='APPROVED',
            ).exclude(submission__user_id__in=blocked_users),
            item=items[-1],
            after=False,
        ) else None
        previous_url = self._cursor_url(request, items[0], reverse=True) if items and self._has_items_after(
            article_bookmarks=Bookmark.objects.filter(user=request.user),
            ugc_bookmarks=UGCBookmark.objects.filter(
                user=request.user,
                submission__status='APPROVED',
            ).exclude(submission__user_id__in=blocked_users),
            item=items[0],
            after=True,
        ) else None

        serializer = CombinedBookmarkSerializer(items, many=True, context={'request': request})
        return Response({
            'results': serializer.data,
            'count': len(items),
            'next': next_url,
            'previous': previous_url,
        })

    @staticmethod
    def _has_items_after(*, article_bookmarks, ugc_bookmarks, item, after):
        cursor = BookmarkCursor(
            created_at=item['created_at'],
            feed_item_type=item['feed_item_type'],
            bookmark_id=item['id'],
        )
        return (
            article_bookmarks.filter(key_filter('article', cursor, after=after)).exists()
            or ugc_bookmarks.filter(key_filter('ugc', cursor, after=after)).exists()
        )

    @staticmethod
    def _cursor_url(request, item, *, reverse):
        query = request.query_params.copy()
        query['cursor'] = encode_cursor(item, reverse=reverse)
        return request.build_absolute_uri(f'{request.path}?{query.urlencode()}')

    @extend_schema(
        tags=['Bookmarks'],
        request=BookmarkCreateSerializer,
        responses={
            201: envelope_serializer(
                'BookmarkCreateEnvelope',
                inline_serializer(
                    name='BookmarkCreateResponse',
                    fields={
                        'id': serializers.CharField(),
                        'message': serializers.CharField(),
                    },
                ),
            ),
            200: envelope_serializer(
                'BookmarkAlreadyExistsEnvelope',
                inline_serializer(
                    name='BookmarkAlreadyExistsResponse',
                    fields={'message': serializers.CharField()},
                ),
            ),
        },
    )
    def post(self, request):
        serializer = BookmarkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        bookmark, created = Bookmark.objects.get_or_create(
            user=request.user,
            article_id=serializer.validated_data['article_id'],
        )

        if not created:
            return Response(
                {'message': 'Article already bookmarked.'},
                status=status.HTTP_200_OK,
            )

        return Response(
            {'id': str(bookmark.id), 'message': 'Bookmarked successfully.'},
            status=status.HTTP_201_CREATED,
        )


class BookmarkDeleteView(APIView):
    """DELETE /api/v1/bookmarks/{id}/"""
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=['Bookmarks'], responses={204: OpenApiResponse(description='Bookmark deleted.')})
    def delete(self, request, bookmark_id):
        bookmark = Bookmark.objects.filter(id=bookmark_id, user=request.user).first()
        if bookmark:
            bookmark.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        ugc_bookmark = UGCBookmark.objects.filter(id=bookmark_id, user=request.user).first()
        if not ugc_bookmark:
            raise NotFound('Bookmark not found.')
        ugc_bookmark.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BookmarkToggleView(APIView):
    """
    POST /api/v1/bookmarks/toggle/
    Convenience endpoint: adds bookmark if absent, removes if present.
    Flutter app uses this for the bookmark button — single tap, no state check needed.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Bookmarks'],
        request=BookmarkCreateSerializer,
        responses={
            200: envelope_serializer(
                'BookmarkToggleEnvelope',
                inline_serializer(
                    name='BookmarkToggleResponse',
                    fields={
                        'bookmarked': serializers.BooleanField(),
                        'message': serializers.CharField(),
                    },
                ),
            ),
            201: envelope_serializer(
                'BookmarkToggleCreatedEnvelope',
                inline_serializer(
                    name='BookmarkToggleCreatedResponse',
                    fields={
                        'bookmarked': serializers.BooleanField(),
                        'message': serializers.CharField(),
                    },
                ),
            ),
        },
    )
    def post(self, request):
        serializer = BookmarkCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        article_id = serializer.validated_data['article_id']

        bookmark = Bookmark.objects.filter(
            user=request.user,
            article_id=article_id,
        ).first()

        if bookmark:
            bookmark.delete()
            return Response({'bookmarked': False, 'message': 'Bookmark removed.'})
        else:
            Bookmark.objects.create(user=request.user, article_id=article_id)
            return Response({'bookmarked': True, 'message': 'Bookmarked.'}, status=201)

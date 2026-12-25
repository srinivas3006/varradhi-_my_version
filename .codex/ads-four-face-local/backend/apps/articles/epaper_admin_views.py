from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.articles.models import EPaper
from apps.articles.serializers import EPaperAdminSerializer
from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser


class EPaperAdminListCreateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin EPapers'],
        parameters=[
            OpenApiParameter('language', str, required=False),
            OpenApiParameter('is_active', bool, required=False),
        ],
        responses={200: EPaperAdminSerializer(many=True)},
    )
    def get(self, request):
        queryset = EPaper.all_objects.filter(deleted_at__isnull=True).order_by('-edition_date', '-created_at')
        language = request.query_params.get('language')
        active = request.query_params.get('is_active')
        if language:
            queryset = queryset.filter(language=language)
        if active in {'true', 'false'}:
            queryset = queryset.filter(is_active=(active == 'true'))
        paginator = CursorPagination()
        paginator.ordering = '-edition_date'
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = EPaperAdminSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=['Admin EPapers'],
        request=EPaperAdminSerializer,
        responses={201: EPaperAdminSerializer},
    )
    def post(self, request):
        serializer = EPaperAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        epaper = serializer.save()
        return Response(EPaperAdminSerializer(epaper, context={'request': request}).data, status=status.HTTP_201_CREATED)


class EPaperAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    def get_epaper(self, epaper_id):
        return EPaper.all_objects.get(id=epaper_id, deleted_at__isnull=True)

    @extend_schema(tags=['Admin EPapers'], responses={200: EPaperAdminSerializer})
    def get(self, request, epaper_id):
        try:
            epaper = self.get_epaper(epaper_id)
        except EPaper.DoesNotExist:
            return Response({'detail': 'EPaper not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(EPaperAdminSerializer(epaper, context={'request': request}).data)

    @extend_schema(
        tags=['Admin EPapers'],
        request=EPaperAdminSerializer,
        responses={200: EPaperAdminSerializer},
    )
    def patch(self, request, epaper_id):
        try:
            epaper = self.get_epaper(epaper_id)
        except EPaper.DoesNotExist:
            return Response({'detail': 'EPaper not found.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = EPaperAdminSerializer(epaper, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        epaper = serializer.save()
        return Response(EPaperAdminSerializer(epaper, context={'request': request}).data)

    @extend_schema(tags=['Admin EPapers'], responses={204: None})
    def delete(self, request, epaper_id):
        try:
            epaper = self.get_epaper(epaper_id)
        except EPaper.DoesNotExist:
            return Response({'detail': 'EPaper not found.'}, status=status.HTTP_404_NOT_FOUND)
        epaper.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class EPaperAdminActivateView(APIView):
    permission_classes = [IsAdminUser]
    is_active = True

    @extend_schema(tags=['Admin EPapers'], request=None, responses={200: EPaperAdminSerializer})
    def post(self, request, epaper_id):
        try:
            epaper = EPaper.all_objects.get(id=epaper_id, deleted_at__isnull=True)
        except EPaper.DoesNotExist:
            return Response({'detail': 'EPaper not found.'}, status=status.HTTP_404_NOT_FOUND)
        epaper.is_active = self.is_active
        epaper.save(update_fields=['is_active', 'updated_at'])
        return Response(EPaperAdminSerializer(epaper, context={'request': request}).data)


class EPaperAdminDeactivateView(EPaperAdminActivateView):
    is_active = False

    @extend_schema(tags=['Admin EPapers'], request=None, responses={200: EPaperAdminSerializer})
    def post(self, request, epaper_id):
        return super().post(request, epaper_id)
